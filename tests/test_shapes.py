import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from groundtruth.shapes import EARTH_R, Shape  # noqa: E402

LAT0, LON0 = 37.87, -122.27
M_PER_DEG_LAT = np.pi / 180 * EARTH_R
M_PER_DEG_LON = M_PER_DEG_LAT * np.cos(np.radians(LAT0))


def pt(x_m, y_m):
    """Lat/lon of a point x meters east, y meters north of (LAT0, LON0)."""
    return LAT0 + y_m / M_PER_DEG_LAT, LON0 + x_m / M_PER_DEG_LON


def shape_from_xy(points, sid="s"):
    lat, lon = zip(*(pt(x, y) for x, y in points))
    xy = np.array(points, dtype=float)
    dist = np.concatenate([[0], np.cumsum(np.sqrt((np.diff(xy, axis=0) ** 2).sum(axis=1)))])
    return Shape(sid, lat, lon, dist)


def test_point_on_straight_shape():
    s = shape_from_xy([(0, 0), (1000, 0)])
    d, off = s.project(*pt(250, 0))
    assert d == pytest.approx(250, abs=1)
    assert off == pytest.approx(0, abs=1)


def test_point_beside_shape_reports_offset():
    s = shape_from_xy([(0, 0), (1000, 0)])
    d, off = s.project(*pt(600, 15))   # 15 m north of the street
    assert d == pytest.approx(600, abs=1)
    assert off == pytest.approx(15, abs=1)


def test_corner():
    # East 500 m, then north 500 m. A point on the northbound leg.
    s = shape_from_xy([(0, 0), (500, 0), (500, 500)])
    d, _ = s.project(*pt(500, 200))
    assert d == pytest.approx(700, abs=1)


def test_points_past_the_ends_clamp():
    s = shape_from_xy([(0, 0), (1000, 0)])
    assert s.project(*pt(-50, 0))[0] == pytest.approx(0, abs=1)
    assert s.project(*pt(1100, 0))[0] == pytest.approx(1000, abs=1)


def test_out_and_back_needs_a_window():
    # Out along the street to x=1000, then back along it (5 m apart, like opposite curbs).
    s = shape_from_xy([(0, 0), (1000, 0), (1000, 5), (0, 5)])
    # A bus at x=300 on the return leg: without a hint, it snaps to the outbound pass.
    lat, lon = pt(300, 4)
    assert s.project(lat, lon)[0] == pytest.approx(1005 + 700, abs=2)  # nearest wins: return leg (y=5)
    lat, lon = pt(300, 1)
    assert s.project(lat, lon)[0] == pytest.approx(300, abs=2)        # nearest wins: outbound leg
    # Knowing the bus is already past the turnaround forces the return pass.
    assert s.project(lat, lon, min_dist=1000)[0] == pytest.approx(1705, abs=2)


def test_empty_window_raises():
    s = shape_from_xy([(0, 0), (1000, 0)])
    with pytest.raises(ValueError):
        s.project(*pt(10, 0), min_dist=2000)
