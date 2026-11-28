import os
import sys

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from groundtruth import arrivals as A  # noqa: E402
from test_shapes import pt, shape_from_xy  # noqa: E402

STRAIGHT = shape_from_xy([(0, 0), (2000, 0)])


def stops(*dists):
    return pd.DataFrame({"stop_sequence": range(1, len(dists) + 1),
                         "stop_id": ["s%d" % i for i in range(1, len(dists) + 1)],
                         "stop_dist": [float(d) for d in dists]})


def pings(points):
    """points: [(time_s, x_m, y_m)] -> arrays for infer_trip."""
    t = np.array([p[0] for p in points], dtype=float)
    lat, lon = zip(*(pt(x, y) for _, x, y in points))
    return t, np.array(lat), np.array(lon)


def test_interpolates_between_bracketing_pings():
    # Bus at 900 m at t=0, 1150 m at t=30 (steady 8.33 m/s). Stop at 1000 m -> arrival point 975 m.
    t, la, lo = pings([(0, 900, 0), (30, 1150, 0)])
    r = A.infer_trip(STRAIGHT, stops(1000), t, la, lo).iloc[0]
    assert r.status == A.STATUS_OK
    assert r.arrival_time == pytest.approx(30 * (975 - 900) / 250, abs=0.1)  # 9 s
    assert r.gap_s == pytest.approx(30)


def test_uses_last_ping_before_point_when_bus_waits():
    # Bus sits at 800 m (red light) for 60 s, then moves on. Arrival must come from the
    # ping that left the light (t=60), not from the first time it was seen at 800 m.
    t, la, lo = pings([(0, 800, 0), (30, 800, 0), (60, 800, 0), (90, 1100, 0)])
    r = A.infer_trip(STRAIGHT, stops(1000), t, la, lo).iloc[0]
    assert r.status == A.STATUS_OK
    assert 60 < r.arrival_time < 90


def test_long_gap_is_unknown_not_guessed():
    t, la, lo = pings([(0, 500, 0), (300, 1500, 0)])
    r = A.infer_trip(STRAIGHT, stops(1000), t, la, lo).iloc[0]
    assert r.status == A.STATUS_GAP
    assert np.isnan(r.arrival_time)


def test_before_first_ping_and_not_reached():
    t, la, lo = pings([(0, 1200, 0), (30, 1400, 0)])
    res = A.infer_trip(STRAIGHT, stops(1000, 1800), t, la, lo)
    assert list(res.status) == [A.STATUS_BEFORE, A.STATUS_NOT_REACHED]


def test_off_route_pings_are_ignored():
    # A ping 300 m to the side (bus not on the route) must not count.
    t, la, lo = pings([(0, 900, 0), (15, 1100, 300), (30, 1150, 0)])
    tr = A.track(STRAIGHT, t, la, lo)
    assert list(tr.on_route) == [True, False, True]
    r = A.crossings(tr, stops(1000)).iloc[0]
    assert r.arrival_time == pytest.approx(9, abs=0.1)


def test_backward_jitter_does_not_move_tracker_back():
    t, la, lo = pings([(0, 1000, 0), (30, 990, 0), (60, 1200, 0)])
    tr = A.track(STRAIGHT, t, la, lo)
    assert list(tr.along.round()) == [1000, 1000, 1200]


def test_out_and_back_tracks_the_right_pass():
    # Out to x=1000, back along a parallel lane 5 m away. Stop on the return pass at x=300
    # (1705 m along). Pings on the return leg sit closer to the outbound lane (y=1),
    # so only tracking picks the right pass.
    s = shape_from_xy([(0, 0), (1000, 0), (1000, 5), (0, 5)])
    t, la, lo = pings([(0, 600, 0), (30, 900, 0), (60, 900, 4), (90, 600, 1), (120, 300, 1), (150, 100, 1)])
    tr = A.track(s, t, la, lo)
    assert tr.along.iloc[-1] == pytest.approx(1905, abs=3)
    r = A.crossings(tr, stops(1705)).iloc[0]
    assert r.status == A.STATUS_OK
    assert 90 < r.arrival_time < 120


def test_infer_all_groups_by_vehicle_and_trip():
    veh = pd.DataFrame({
        "vehicle_id": ["v1"] * 2 + ["v2"] * 2,
        "trip_id": ["T1"] * 2 + ["T2"] * 2,
        "start_date": ["20261127"] * 4,
        "position_timestamp": [0, 30, 0, 30],
        "latitude": [pt(900, 0)[0], pt(1150, 0)[0]] * 2,
        "longitude": [pt(900, 0)[1], pt(1150, 0)[1]] * 2,
    })
    trips = pd.DataFrame({"trip_id": ["T1", "T2"], "shape_id": ["s", "s"]})
    st = pd.DataFrame({"trip_id": ["T1", "T2"], "stop_sequence": ["1", "1"],
                       "stop_id": ["a", "a"], "shape_dist_traveled": ["1000", "1000"]})
    res = A.infer_all(veh, {"s": STRAIGHT}, trips, st)
    assert len(res) == 2
    assert set(res.vehicle_id) == {"v1", "v2"}
    assert (res.status == A.STATUS_OK).all()
