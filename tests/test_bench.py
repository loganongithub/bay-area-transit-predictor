"""Bench: dataset building, split rules, lookahead check, baselines."""

import os
import sys

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from bench import models, run  # noqa: E402
from bench.dataset import build_examples  # noqa: E402
from scoring import caltrans  # noqa: E402

A0 = 1_764_400_000.0   # arbitrary unix time


def examples(n_stops=3, shift_s=0.0, route="51B"):
    """Predictions every 30 s over the 30 min before each stop's arrival; AC is `shift_s` early."""
    rows = []
    for k in range(n_stops):
        arr = A0 + 600 * k
        for made in np.arange(arr - 1800 + 15, arr, 30.0):
            rows.append({"trip_id": "T", "start_date": "20261128", "stop_sequence": k + 1,
                         "route_id": route, "stop_id": "S%d" % k, "vehicle_id": "V",
                         "made_at": made, "act_predicted": arr - shift_s,
                         "scheduled_time": arr - 60, "arrival_time": arr})
    df = pd.DataFrame(rows)
    df["route_id"] = df.route_id.astype("category")
    return df


def test_split_must_not_overlap_or_train_on_the_future():
    run.check_split(["2026-11-28"], ["2026-11-29"])
    with pytest.raises(ValueError):
        run.check_split(["2026-11-28", "2026-11-29"], ["2026-11-29"])
    with pytest.raises(ValueError):
        run.check_split(["2026-11-30"], ["2026-11-29"])


def test_model_never_sees_the_label():
    seen = {}

    class Spy(models.ACTransit):
        def predict(self, X):
            seen["cols"] = set(X.columns)
            return super().predict(X)

    ex = examples()
    run.evaluate(Spy(), "spy", ex, ex)
    assert "arrival_time" not in seen["cols"] and "act_predicted" in seen["cols"]


class PeeksAtLaterRows:
    """Cheats: uses AC Transit's LAST prediction for each stop, which comes from the future."""

    def fit(self, train):
        return self

    def predict(self, X):
        return X.groupby(caltrans.KEY).act_predicted.transform("last").to_numpy()


def test_lookahead_is_caught():
    ex = examples(shift_s=0)
    ex["act_predicted"] = ex.act_predicted + (ex.arrival_time - ex.made_at) / 10   # converges late
    with pytest.raises(ValueError, match="looks ahead"):
        run.evaluate(PeeksAtLaterRows(), "cheat", ex, ex)


def test_honest_baselines_pass_the_lookahead_check():
    ex = examples(shift_s=90)
    board = run.evaluate(models.RouteHorizonBias(min_rows=10), "bias", ex, ex)
    assert list(board.predictor) == ["AC Transit", "timetable", "bias"]


def test_all_predictors_scored_on_the_same_minutes():
    ex = examples(shift_s=90)
    board = run.evaluate(models.RouteHorizonBias(min_rows=10), "bias", ex, ex)
    assert board.minutes.nunique() == 1 and board.minutes.iloc[0] == 3 * 30


def test_route_bias_learns_a_constant_offset():
    train = examples(shift_s=120)              # buses arrive 2 min after AC Transit says
    m = models.RouteHorizonBias(min_rows=10).fit(train)
    test = examples(shift_s=120)
    pred = m.predict(run.features(test))
    assert np.allclose(pred, test.arrival_time)


def test_route_bias_falls_back_for_unseen_routes():
    m = models.RouteHorizonBias(min_rows=10).fit(examples(shift_s=120, route="51B"))
    test = examples(shift_s=120, route="NEW")
    assert np.allclose(m.predict(run.features(test)), test.arrival_time)


def test_scoring_matches_the_scoreboard_path():
    ex = examples(shift_s=45)
    bins = run.score_bins(ex, ex.act_predicted.to_numpy())
    preds = ex[caltrans.KEY + ["made_at"]].assign(predicted_time=ex.act_predicted)
    ref = caltrans.minute_bins(caltrans.score_predictions(preds, ex[caltrans.KEY + ["arrival_time"]]
                                                          .drop_duplicates(caltrans.KEY)))
    assert bins.accurate.sum() == ref.accurate.sum() and len(bins) == len(ref)


def test_build_examples_dedupes_across_batches(tmp_path):
    arr = A0
    made = np.arange(arr - 600, arr, 30.0)
    tu = pd.DataFrame({"received_utc": made + 20, "trip_id": "T", "start_date": "20261128",
                       "stop_sequence": 1, "trip_update_timestamp": made, "feed_timestamp": made,
                       "arrival_time": arr + 30.0, "departure_time": np.nan,
                       "trip_schedule_relationship": "SCHEDULED", "stop_schedule_relationship": "SCHEDULED"})
    tu = pd.concat([tu, tu.iloc[[9]]]).sort_values("received_utc")   # one poll repeated at the batch edge
    path = tmp_path / "tu.parquet"
    tu.to_parquet(path, index=False)
    arrivals = pd.DataFrame({"trip_id": ["T"], "start_date": ["20261128"], "stop_sequence": [1],
                             "route_id": ["51B"], "stop_id": ["S"], "vehicle_id": ["V"],
                             "scheduled_time": [arr - 60], "arrival_time": [arr]})
    ex = build_examples(str(path), arrivals, batch_rows=10)
    assert len(ex) == len(made) and ex.made_at.is_unique
    assert (ex.act_predicted == arr + 30).all() and (ex.arrival_time == arr).all()
