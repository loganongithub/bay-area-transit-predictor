"""Predictors for the bench. A model is any class with:

    fit(train)   train: example rows (bench.dataset COLUMNS + day), INCLUDING arrival_time
    predict(X)   X: the same columns WITHOUT arrival_time; return predicted arrival
                 times (unix seconds), one per row, in X's order

Rules (the bench checks the first two; the last is on you):
  1. predict() never sees arrival_time: it's dropped before the call.
  2. No lookahead: a row's prediction may only use that row and fitted state. Using
     other test rows (e.g. a LATER AC Transit prediction for the same stop) is
     cheating, and bench.run fails the model if its predictions change when rows
     made after a cutoff are removed.
  3. Any feature you add must be knowable at made_at (e.g. vehicle positions up to
     made_at, never after).

The three below are baselines, not the project's model: that one is yours to write
(put it in its own file and pass --model yourfile:YourClass).
"""

import numpy as np
import pandas as pd


class ACTransit:
    """The official prediction, unchanged. The number to beat."""

    def fit(self, train):
        return self

    def predict(self, X):
        return X.act_predicted.to_numpy(dtype=float)


class Timetable:
    """The printed schedule."""

    def fit(self, train):
        return self

    def predict(self, X):
        return X.scheduled_time.to_numpy(dtype=float)


HORIZON_EDGES = [0, 2, 5, 10, 20, np.inf]   # minutes ahead, by AC Transit's own prediction


def horizon_bucket(X):
    ahead = (X.act_predicted - X.made_at) / 60
    return pd.cut(ahead.clip(lower=0), HORIZON_EDGES, right=False, labels=False).astype(int)


class RouteHorizonBias:
    """AC Transit's prediction plus its typical error for that route and horizon.

    A worked example of the interface, deliberately simple. It shifts by the MEDIAN
    error, which isn't what maximizes the Caltrans score (the band is lopsided:
    earliness is punished more), so there is room to do better even within this idea.
    """

    def __init__(self, min_rows=200):
        self.min_rows = min_rows

    def fit(self, train):
        t = train.assign(bucket=horizon_bucket(train), err=train.arrival_time - train.act_predicted)
        self.overall = t.groupby("bucket").err.median()
        t["route_id"] = t.route_id.astype(str)
        g = t.groupby(["route_id", "bucket"]).err.agg(["median", "size"]).reset_index()
        # Routes with too little data for a bucket fall back to the all-route median.
        self.by_route = g.loc[g["size"] >= self.min_rows, ["route_id", "bucket", "median"]]
        return self

    def predict(self, X):
        b = horizon_bucket(X).to_numpy()
        keys = pd.DataFrame({"route_id": X.route_id.astype(str).to_numpy(), "bucket": b})
        shift = keys.merge(self.by_route, on=["route_id", "bucket"], how="left")["median"].to_numpy()
        fallback = self.overall.reindex(b).fillna(0).to_numpy()
        shift = np.where(np.isnan(shift), fallback, shift)
        return X.act_predicted.to_numpy(dtype=float) + shift
