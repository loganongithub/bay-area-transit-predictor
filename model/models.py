"""The project's predictors. Each corrects AC Transit's own prediction.

  BandShift         AC Transit + the shift that maximizes Caltrans accuracy, per route and horizon.
  Boosted           AC Transit + a gradient-boosted estimate of its error (median, L1 loss).
  BoostedGated      Boosted, but per horizon bucket it keeps AC Transit's own prediction where
                    AC Transit was more accurate on held-out training trips.
  BoostedBandShift  Boosted + a per-horizon band shift. Kept to show that the shift games the
                    metric (Caltrans score up, accuracy with the true T down; see model/shift.py).

Every feature comes from the row itself (its own prediction, schedule, route, time of
day). None looks at other rows of the same trip-stop: the bench only keeps predictions
made in the 30 min before the real arrival, so "is there an earlier row?" would leak
when the bus actually came.

  python -m bench.run --train 2026-11-27 2026-11-28 --test 2026-11-29 --model model.models:BoostedGated
"""

import numpy as np
import pandas as pd

from bench.models import horizon_bucket
from model.shift import best_shift
from scoring import caltrans

TZ = "America/Los_Angeles"


def bucket_shifts(error_min, t_min, bucket):
    """Best shift per horizon bucket: {bucket: minutes}."""
    df = pd.DataFrame({"e": np.asarray(error_min), "t": np.asarray(t_min), "b": np.asarray(bucket)})
    return {b: best_shift(g.e, g.t) for b, g in df.groupby("b")}


def apply_shifts(shifts, bucket):
    return pd.Series(np.asarray(bucket)).map(shifts).fillna(0).to_numpy(dtype=float)


class BandShift:
    """AC Transit + the band-optimal shift for (route, horizon), falling back to the horizon alone."""

    def __init__(self, min_rows=500, max_rows=4_000_000, seed=0):
        self.min_rows, self.max_rows, self.seed = min_rows, max_rows, seed

    def fit(self, train):
        if len(train) > self.max_rows:
            train = train.sample(n=self.max_rows, random_state=self.seed)
        e = (train.arrival_time - train.act_predicted) / 60
        t = (train.act_predicted - train.made_at) / 60
        b = horizon_bucket(train)
        self.overall = bucket_shifts(e, t, b)
        df = pd.DataFrame({"route": train.route_id.astype(str).to_numpy(), "b": b.to_numpy(),
                           "e": e.to_numpy(), "t": t.to_numpy()})
        self.by_route = {k: best_shift(g.e, g.t)
                         for k, g in df.groupby(["route", "b"]) if len(g) >= self.min_rows}
        return self

    def predict(self, X):
        b = horizon_bucket(X).to_numpy()
        routes = X.route_id.astype(str).to_numpy()
        fallback = apply_shifts(self.overall, b)
        table = pd.DataFrame([(r, k, s) for (r, k), s in self.by_route.items()], columns=["route", "b", "s"])
        keys = pd.DataFrame({"route": routes, "b": b})
        shift = keys.merge(table, on=["route", "b"], how="left")["s"].to_numpy()
        shift = np.where(np.isnan(shift), fallback, shift)
        return X.act_predicted.to_numpy(dtype=float) + 60 * shift


def row_features(X, routes):
    local = pd.to_datetime(X.made_at.to_numpy(), unit="s", utc=True).tz_convert(TZ)
    return pd.DataFrame({
        "t_ahead": ((X.act_predicted - X.made_at) / 60).to_numpy(dtype=float),          # how far ahead AC predicts
        "vs_schedule": ((X.act_predicted - X.scheduled_time) / 60).to_numpy(dtype=float),  # AC's predicted lateness
        "stop_sequence": X.stop_sequence.to_numpy(dtype=float),                         # how far along the trip
        "hour": np.asarray(local.hour + local.minute / 60, dtype=float),                # local time of day
        "route": pd.Categorical(X.route_id.astype(str).to_numpy(), categories=routes),  # unseen route -> missing
    })


class Boosted:
    """AC Transit + LightGBM's estimate of AC Transit's error (median, L1 loss).

    Subclasses use trips held out from the tree fit (whole trips, so a trip's rows are
    never on both sides) to decide a per-horizon adjustment: see `mode`.
    """

    mode = "none"   # "none" | "gate" | "shift"

    def __init__(self, max_rows=3_000_000, calib_frac=0.2, n_estimators=400, min_child_samples=500, seed=0):
        self.max_rows, self.calib_frac, self.n_estimators, self.seed = max_rows, calib_frac, n_estimators, seed
        self.min_child_samples = min_child_samples

    def fit(self, train):
        import lightgbm as lgb
        if len(train) > self.max_rows:
            train = train.sample(n=self.max_rows, random_state=self.seed)
        self.routes = sorted(train.route_id.astype(str).unique())
        F = row_features(train, self.routes)
        y = ((train.arrival_time - train.act_predicted) / 60).to_numpy(dtype=float)
        trips = (train.trip_id.astype(str) + "|" + train.start_date.astype(str)).to_numpy()
        uniq = np.unique(trips)
        rng = np.random.default_rng(self.seed)
        n_held = max(1, int(len(uniq) * self.calib_frac)) if self.mode != "none" and len(uniq) > 1 else 0
        held = np.isin(trips, rng.choice(uniq, size=n_held, replace=False))
        params = {"objective": "l1", "learning_rate": 0.05, "num_leaves": 63,
                  "min_data_in_leaf": self.min_child_samples, "bagging_fraction": 0.8, "bagging_freq": 1,
                  "seed": self.seed, "verbose": -1}
        self.gbm = lgb.train(params, lgb.Dataset(F[~held], y[~held]), num_boost_round=self.n_estimators)
        self.shifts, self.use_model = {}, {}
        if held.any():
            c = self.gbm.predict(F[held])
            e, t, b = y[held], F.t_ahead.to_numpy()[held], horizon_bucket(train[held]).to_numpy()
            if self.mode == "shift":
                self.shifts = bucket_shifts(e - c, t + c, b)
            elif self.mode == "gate":
                lead = e + t   # real minutes to arrival (A - M): the honest band, same for both
                for k in np.unique(b):
                    m = b == k
                    self.use_model[k] = (caltrans.is_accurate(e[m] - c[m], lead[m]).mean()
                                         > caltrans.is_accurate(e[m], lead[m]).mean())
        return self

    def predict(self, X):
        b = horizon_bucket(X)
        corr = self.gbm.predict(row_features(X, self.routes))
        if self.mode == "gate":
            corr = corr * b.map(self.use_model).fillna(True).to_numpy(dtype=float)
        corr = corr + apply_shifts(self.shifts, b)
        return X.act_predicted.to_numpy(dtype=float) + 60 * corr


class BoostedGated(Boosted):
    mode = "gate"


class BoostedBandShift(Boosted):
    mode = "shift"
