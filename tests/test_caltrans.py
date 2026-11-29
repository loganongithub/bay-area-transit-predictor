import os
import sys

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from scoring import caltrans as C  # noqa: E402


def test_band_matches_caltrans_table():
    # The published table (minutes): T=0 -> -0.26/+0.41, T=10 -> -2.42/+2.44, T=30 -> -3.44/+3.45
    lo, hi = C.band([0, 10, 30])
    assert lo == pytest.approx([-0.26, -2.42, -3.44], abs=0.01)
    assert hi == pytest.approx([0.41, 2.44, 3.45], abs=0.01)


def test_accuracy_is_lopsided_near_arrival():
    # 20 s late at T=0 is fine (< 24.6 s); 20 s early is not (> 15.7 s).
    assert C.is_accurate(20 / 60, 0)
    assert not C.is_accurate(-20 / 60, 0)


A = 10_000.0  # actual arrival (unix s), arbitrary


def arrivals():
    return pd.DataFrame({"trip_id": ["T"], "start_date": ["20261127"], "stop_sequence": [5],
                         "arrival_time": [A], "scheduled_time": [A - 300]})


def preds(rows):
    """rows: [(made_at, predicted_time)]"""
    return pd.DataFrame({"trip_id": "T", "start_date": "20261127", "stop_sequence": 5,
                         "made_at": [r[0] for r in rows], "predicted_time": [r[1] for r in rows]})


def test_score_bins_and_horizon():
    p = preds([(A - 45 * 60, A),        # 45 min ahead: outside the 30-min horizon
               (A - 10 * 60 - 20, A),   # bin 11
               (A - 10 * 60 - 50, A),   # bin 11 (two predictions -> complete)
               (A - 30, A + 600),       # bin 1, 10 min off at T=10.5: inaccurate
               (A + 30, A)])            # made after arrival: ignored
    s = C.score_predictions(p, arrivals())
    assert sorted(s.minute_bin) == [1, 11, 11]
    m = C.minute_bins(s).set_index("minute_bin")
    assert m.loc[11, "complete"] and m.loc[11, "accurate"]
    assert not m.loc[1, "complete"] and not m.loc[1, "accurate"]
    assert m.loc[1, "early"]   # bus came 10 min before predicted


def test_bin_uses_latest_prediction():
    p = preds([(A - 100, A + 600), (A - 70, A)])   # same bin 2; the later one is right
    m = C.minute_bins(C.score_predictions(p, arrivals()))
    assert len(m) == 1 and m.accurate.iloc[0]


def test_ambiguous_actual_is_dropped():
    a = pd.concat([arrivals(), arrivals().assign(arrival_time=A + 120)])
    assert len(C.score_predictions(preds([(A - 60, A)]), a)) == 0


def test_act_predictions_dedupes_and_filters():
    u = pd.DataFrame({
        "trip_id": ["T", "T", "T", "X"], "start_date": "20261127", "stop_sequence": [5.0, 5.0, 6.0, 1.0],
        "trip_update_timestamp": [100, 100, 100, 100], "feed_timestamp": [110, 140, 110, 110],
        "arrival_time": [1000, 1000, np.nan, 2000], "departure_time": [np.nan, np.nan, 1500, np.nan],
        "trip_schedule_relationship": ["SCHEDULED", "SCHEDULED", "SCHEDULED", "CANCELED"],
        "stop_schedule_relationship": ["SCHEDULED", "SCHEDULED", "SCHEDULED", "SCHEDULED"]})
    p = C.act_predictions(u)
    assert len(p) == 2                                   # duplicate poll collapsed, canceled dropped
    assert p.set_index("stop_sequence").loc[6, "predicted_time"] == 1500  # departure fallback


def test_schedule_baseline_uses_same_bins():
    p = preds([(A - 100, A), (A - 70, A), (A - 600, A)])
    s = C.score_predictions(p, arrivals())
    sp = C.schedule_predictions(C.minute_bins(s), arrivals())
    assert len(sp) == 2 and (sp.predicted_time == A - 300).all()


def test_combine_bins_equals_scoring_all_at_once():
    # Same trip-stop, bin 2 holds made_at 100 s and 70 s before A; the 70 s one was polled
    # twice (once in each chunk). Chunked merge must match scoring everything together.
    rows = [(A - 100, A + 600), (A - 70, A), (A - 70, A), (A - 30, A + 5)]
    whole = C.minute_bins(C.score_predictions(preds(rows).drop_duplicates(), arrivals()))
    parts = [C.minute_bins(C.score_predictions(preds(rows[:2]), arrivals())),
             C.minute_bins(C.score_predictions(preds(rows[2:]), arrivals()))]
    merged = C.combine_bins(parts)
    cols = ["minute_bin", "n_predictions", "made_at", "accurate", "complete"]
    pd.testing.assert_frame_equal(merged.sort_values("minute_bin")[cols].reset_index(drop=True),
                                  whole.sort_values("minute_bin")[cols].reset_index(drop=True))
    assert merged.set_index("minute_bin").loc[2, "n_predictions"] == 2   # boundary duplicate not double-counted
