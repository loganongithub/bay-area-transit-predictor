"""Pipeline tests that need no database (aggregation and row shaping).

The database round trip is tested by tests/test_db.py when TEST_DATABASE_URL is set.
"""
import os
import sys

import numpy as np
import pandas as pd
import pytest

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


def test_expand_days_ranges_and_singles():
    assert daily.expand_days(["2026-11-30..2026-12-02", "2026-11-27", "2026-12-01"]) == \
        ["2026-11-27", "2026-11-30", "2026-12-01", "2026-12-02"]


def test_expand_days_rejects_bad_input():
    import pytest
    for bad in (["2026-12-02..2026-11-30"], ["2026-13-01"], ["yesterday"]):
        with pytest.raises(ValueError):
            daily.expand_days(bad)


def test_remove_day_files_keeps_other_days_and_static(tmp_path):
    keep = [tmp_path / "raw" / "act_vehicles" / "2026-11-28" / "a.pb.gz",
            tmp_path / "tables" / "act_vehicles" / "2026-11-28.parquet",
            tmp_path / "raw" / "static" / "act" / "2026-11-27" / "act.zip"]
    gone = [tmp_path / "raw" / "act_vehicles" / "2026-11-27" / "a.pb.gz",
            tmp_path / "raw" / "act_tripupdates" / "2026-11-27" / "a.pb.gz",
            tmp_path / "tables" / "act_tripupdates" / "2026-11-27.parquet"]
    for f in keep + gone:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"x")
    daily.remove_day_files("2026-11-27", str(tmp_path))
    assert all(f.exists() for f in keep) and not any(f.exists() for f in gone)


def test_report_loaded_is_silent_without_namespace(monkeypatch):
    monkeypatch.delenv("METRICS_NAMESPACE", raising=False)
    daily.report_loaded("2026-11-28")   # must not import boto3 or touch the network


def test_connect_retries_until_the_database_answers(monkeypatch):
    import psycopg
    calls, waits = [], []

    def flaky(url):
        calls.append(url)
        if len(calls) < 3:
            raise psycopg.OperationalError("failed to resolve host 'postgres'")
        return "conn"

    monkeypatch.setattr(psycopg, "connect", flaky)
    assert daily.connect_with_retry("u", sleep=waits.append) == "conn"
    assert len(calls) == 3 and waits == [15, 15]


def test_connect_gives_up_after_the_last_attempt(monkeypatch):
    import psycopg

    def down(url):
        raise psycopg.OperationalError("down")

    monkeypatch.setattr(psycopg, "connect", down)
    with pytest.raises(psycopg.OperationalError):
        daily.connect_with_retry("u", attempts=3, sleep=lambda s: None)
