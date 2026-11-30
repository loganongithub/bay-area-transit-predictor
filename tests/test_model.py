"""The project's models: band-shift search and the boosted model, through the bench's rules."""

import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from bench import run  # noqa: E402
from model import models, shift  # noqa: E402
from tests.test_bench import examples  # noqa: E402


def test_best_shift_keeps_already_accurate_predictions_accurate():
    # AC Transit always 60 s early (error +1 min), far enough ahead that the band is wide.
    e = np.full(1000, 1.0)
    t = np.full(1000, 10.0)
    assert shift.accurate_share(e, t, shift.best_shift(e, t)) == 1.0


def test_best_shift_ties_go_to_the_smallest_move():
    # Already perfect and far ahead: many shifts are all 100% accurate; don't move the prediction.
    assert shift.best_shift(np.zeros(100), np.full(100, 20.0)) == 0.0


def test_best_shift_fixes_errors_outside_the_band():
    # 0.5 min ahead the band is about -0.6..+0.7 min: a 2-minute error is never accurate unshifted.
    e = np.full(500, 2.0)
    t = np.full(500, 0.5)
    assert shift.accurate_share(e, t, 0.0) == 0.0
    s = shift.best_shift(e, t)
    assert shift.accurate_share(e, t, s) == 1.0 and 0.5 < s < 3.0


def test_best_shift_beats_or_ties_the_median():
    rng = np.random.default_rng(0)
    e = rng.gamma(2.0, 0.5, 5000) - 0.6          # skewed like real errors: long late tail
    t = rng.uniform(0, 2, 5000)
    s = shift.best_shift(e, t)
    assert shift.accurate_share(e, t, s) >= shift.accurate_share(e, t, np.median(e))


def two_routes(n_stops=40):
    a = examples(n_stops=n_stops, shift_s=90, route="51B")       # AC Transit 90 s early
    b = examples(n_stops=n_stops, shift_s=-30, route="6")        # 30 s late
    df = pd.concat([a, b], ignore_index=True)
    df["trip_id"] = df.route_id.astype(str) + "-" + df.stop_sequence.astype(str)   # many trips
    df["route_id"] = df.route_id.astype(str).astype("category")
    return df


def test_band_shift_learns_per_route_and_passes_the_bench():
    ex = two_routes()
    board = run.evaluate(models.BandShift(min_rows=10), "band", ex, ex).set_index("predictor")
    assert board.loc["band", "accurate_%"] > board.loc["AC Transit", "accurate_%"]


def test_boosted_models_beat_ac_and_pass_the_lookahead_check():
    ex = two_routes()
    for cls in (models.Boosted, models.BoostedGated, models.BoostedBandShift):
        m = cls(n_estimators=50, min_child_samples=5)
        board = run.evaluate(m, "boosted", ex, ex).set_index("predictor")
        assert board.loc["boosted", "abs_err_min"] < board.loc["AC Transit", "abs_err_min"]


def test_unseen_route_still_gets_a_finite_prediction():
    ex = two_routes()
    m = models.Boosted(n_estimators=20, min_child_samples=5).fit(ex)
    X = run.features(ex).assign(route_id=pd.Categorical(["NEW"] * len(ex)))
    assert np.isfinite(m.predict(X)).all()


def test_gate_keeps_ac_transit_where_it_is_already_right():
    ex = examples(n_stops=60, shift_s=0.0)                        # AC Transit perfect everywhere
    ex["trip_id"] = "T" + ex.stop_sequence.astype(str)
    m = models.BoostedGated(n_estimators=20, min_child_samples=5).fit(ex)
    pred = m.predict(run.features(ex))
    assert np.allclose(pred, ex.act_predicted, atol=1.0)
