"""Database round trip. Skipped unless TEST_DATABASE_URL points at a throwaway Postgres, e.g.

  docker run -d --name transit-pg-test -e POSTGRES_PASSWORD=test -p 55432:5432 postgres:17
  $env:TEST_DATABASE_URL = "postgresql://postgres:test@localhost:55432/postgres"

It drops and recreates the project's tables, so never point it at real data.
"""
import os
import sys

import pandas as pd
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from pipeline import daily  # noqa: E402
from scoring import caltrans  # noqa: E402
from test_pipeline import A, scored  # noqa: E402

URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL not set")


@pytest.fixture
def conn():
    psycopg = pytest.importorskip("psycopg")
    with psycopg.connect(URL) as c:
        c.execute("DROP VIEW IF EXISTS scoreboard; DROP TABLE IF EXISTS daily_scores, arrivals, predictors, runs")
        daily.apply_schema(c)
        c.commit()
        yield c


def result(arrival_time=A):
    arrivals = pd.DataFrame({
        "trip_id": ["T", "U"], "start_date": "20261127", "stop_sequence": [5, 3], "vehicle_id": "v",
        "stop_id": ["a", "b"], "route_id": ["51B", "6"], "arrival_time": arrival_time,
        "scheduled_time": [A - 60, None], "gap_s": 30.0, "status": "ok"})
    agg = daily.aggregate(caltrans.minute_bins(scored()), {"T": "51B", "U": "6"})
    return {"static_zip": "act_test.zip", "arrivals": arrivals,
            "scores": {"actransit": agg, "timetable": agg}, "trip_stops": {"actransit": 2, "timetable": 2}}


def test_load_and_scoreboard(conn):
    daily.load_day(conn, "2026-11-27", result())
    assert conn.execute("SELECT count(*) FROM arrivals").fetchone()[0] == 2
    row = conn.execute("SELECT minutes, pct_accurate, pct_early FROM scoreboard "
                       "WHERE predictor = 'actransit'").fetchone()
    assert row[0] == 2 and float(row[1]) == 50.0 and float(row[2]) == 50.0
    assert conn.execute("SELECT status, n_arrivals FROM runs").fetchone() == ("done", 2)


def test_rerun_replaces_instead_of_duplicating(conn):
    daily.load_day(conn, "2026-11-27", result())
    daily.load_day(conn, "2026-11-27", result(arrival_time=A + 5))
    assert conn.execute("SELECT count(*) FROM runs").fetchone()[0] == 1
    assert conn.execute("SELECT count(*) FROM arrivals").fetchone()[0] == 2
    assert conn.execute("SELECT count(*) FROM daily_scores WHERE predictor = 'actransit'").fetchone()[0] == 2
    t = conn.execute("SELECT extract(epoch FROM arrival_time) FROM arrivals WHERE trip_id = 'T'").fetchone()[0]
    assert float(t) == A + 5


def test_failed_load_leaves_previous_day_intact(conn):
    daily.load_day(conn, "2026-11-27", result())
    bad = result()
    bad["scores"] = {"no_such_predictor": daily.aggregate(caltrans.minute_bins(scored()), {})}     # violates the predictors foreign key
    with pytest.raises(Exception):
        daily.load_day(conn, "2026-11-27", bad)
    conn.rollback()
    assert conn.execute("SELECT count(*) FROM arrivals").fetchone()[0] == 2
    assert conn.execute("SELECT count(*) FROM runs WHERE status = 'done'").fetchone()[0] == 1
