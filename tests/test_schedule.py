import os
import sys
from datetime import datetime

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from groundtruth import schedule as S  # noqa: E402


def local(*args):
    return datetime(*args, tzinfo=S.TZ).timestamp()


def test_normal_time():
    assert S.scheduled_unix("20261127", "12:37:00") == local(2026, 11, 27, 12, 37)


def test_past_midnight_belongs_to_next_morning():
    assert S.scheduled_unix("20261126", "25:10:00") == local(2026, 11, 27, 1, 10)


def test_dst_change_day_uses_noon_minus_12h():
    # 2027-03-14: clocks jump 2am -> 3am. Noon PDT = 19:00 UTC; minus 12 h = 07:00 UTC
    # (11pm PST the night before). +8 h = 15:00 UTC = 8am PDT, matching the clock.
    assert S.scheduled_unix("20270314", "08:00:00") == local(2027, 3, 14, 8, 0)


def arrivals(late_min, trip="T", n=5):
    zero = S.service_day_zero("20261126")
    return pd.DataFrame({
        "vehicle_id": "v", "trip_id": trip, "start_date": "20261126",
        "stop_sequence": range(1, n + 1), "status": "ok",
        "arrival_time": [zero + 15 * 3600 + i * 60 + late_min * 60 for i in range(n)]})


def stop_times(trip="T", n=5):
    return pd.DataFrame({"trip_id": trip, "stop_sequence": [str(i) for i in range(1, n + 1)],
                         "arrival_time": ["15:%02d:00" % (i - 1) for i in range(1, n + 1)]})


def test_late_trip_is_kept():
    out = S.flag_stale_trips(arrivals(late_min=12), stop_times())
    assert (out.status == "ok").all()
    assert out.late_s.iloc[0] == pytest.approx(12 * 60)


def test_hours_off_trip_is_flagged():
    out = S.flag_stale_trips(arrivals(late_min=9 * 60), stop_times())
    assert (out.status == S.STATUS_STALE).all()
    assert out.arrival_time.isna().all()
