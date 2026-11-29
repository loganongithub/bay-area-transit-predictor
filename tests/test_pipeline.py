"""Pipeline tests that need no database (aggregation and row shaping).

The database round trip is tested by tests/test_db.py when TEST_DATABASE_URL is set.
"""
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from pipeline import daily  # noqa: E402
from scoring import caltrans  # noqa: E402

A = 10_000.0


def scored():
    # Two trips on two routes; trip T has two predictions in bin 2 (complete), U one in bin 1.
    return pd.DataFrame({
        "trip_id": ["T", "T", "U"], "start_date": "20261127", "stop_sequence": [5, 5, 3],
        "made_at": [A - 100, A - 70, A - 30], "predicted_time": [A, A, A + 600],
        "arrival_time": A, "minute_bin": [2, 2, 1], "t_min": [100 / 60, 70 / 60, 630 / 60],
        "error_min": [0.0, 0.0, -10.0], "accurate": [True, True, False],
        "early": [False, False, True], "late": [False, False, False]})


def test_aggregate_counts_add_up():
    agg = daily.aggregate(caltrans.minute_bins(scored()), {"T": "51B", "U": "6"}).set_index("route_id")
    assert agg.loc["51B", "minutes"] == 1 and agg.loc["51B", "complete"] == 1
    assert agg.loc["51B", "n_predictions"] == 2 and agg.loc["51B", "accurate"] == 1
    assert agg.loc["6", "early"] == 1 and agg.loc["6", "sum_error_min"] == -10.0
    assert (agg.accurate + agg.early + agg.late == agg.minutes).all()   # the table's CHECK


def test_arrival_rows_keep_only_inferred_stops():
    a = pd.DataFrame({
        "trip_id": ["T", "T", "T"], "start_date": ["20261127", "20261127", None],
        "stop_sequence": [1, 2, 3], "vehicle_id": "v", "stop_id": ["a", "b", "c"], "route_id": "51B",
        "arrival_time": [A, np.nan, A], "scheduled_time": [A - 60, np.nan, np.nan],
        "gap_s": [30.0, np.nan, 30.0], "status": ["ok", "gap_too_long", "ok"]})
    rows = daily.arrival_rows(a)
    assert list(rows.stop_sequence) == [1]                  # gap row and no-date row dropped
    assert str(rows.arrival_time.iloc[0].tz) == "UTC"


def test_none_converts_missing_values():
    assert daily._none(np.nan) is None and daily._none(pd.NaT) is None
    assert daily._none("x") == "x" and daily._none(3) == 3
