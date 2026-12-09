"""model.breakdown: per-route / per-horizon comparison tables and the early-miss summary."""

import os
import sys

import pandas as pd
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from model import breakdown  # noqa: E402


def bins(rows):
    """Minute bins as score_bins returns them, plus route_id. rows: (trip, bin, route, error_min, early, late)."""
    df = pd.DataFrame(rows, columns=["trip_id", "minute_bin", "route_id", "error_min", "early", "late"])
    return df.assign(start_date="20261203", stop_sequence=1, t_min=df.minute_bin - 0.5)


AC = bins([("a", 10, "1", 0.0, False, False),
           ("b", 10, "1", 3.0, False, True),
           ("c", 2, "2", -2.0, True, False),
           ("d", 2, "2", 0.0, False, False)])
MODEL = bins([("a", 10, "1", 0.0, False, False),
              ("b", 10, "1", 1.0, False, False),
              ("c", 2, "2", -2.5, True, False),
              ("d", 2, "2", -3.0, True, False)])


def test_stats_per_route():
    s = breakdown.stats(AC, "route_id")
    assert s.loc["1", "minutes"] == 2
    assert s.loc["1", "mae"] == pytest.approx(1.5)
    assert s.loc["1", "late_%"] == pytest.approx(50.0)
    assert s.loc["2", "early_%"] == pytest.approx(50.0)


def test_compare_reports_model_minus_ac():
    t = breakdown.compare(AC, MODEL, "route_id")
    assert t.loc["1", ("d", "mae_min")] == pytest.approx(0.5 - 1.5)
    assert t.loc["1", ("d", "trueT_pts")] == pytest.approx(t.loc["1", ("model", "trueT_%")] - t.loc["1", ("ac", "trueT_%")])


def test_early_misses_counts_only_the_models_and_matches_ac_by_bin():
    e = breakdown.early_misses(AC, MODEL)
    assert e["n"] == 2                                   # trips c and d
    assert e["also_early_ac_%"] == pytest.approx(50.0)   # only c was early under AC Transit too
    assert e["median_min_early"] == pytest.approx(2.75)
    assert e["within_5min_%"] == pytest.approx(100.0)
