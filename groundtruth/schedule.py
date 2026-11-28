"""Scheduled times as real timestamps, and a sanity check against them.

GTFS stop times are "HH:MM:SS since the start of the service day", and can
exceed 24:00:00 (25:10:00 = 1:10 am the next morning, on a trip belonging to
the previous day's service). The service day's zero point is defined as
"noon minus 12 hours" in local time, which equals midnight except on
daylight-saving change days.
"""

from datetime import datetime
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

TZ = ZoneInfo("America/Los_Angeles")
STALE_TRIP_MIN = 60   # whole trip this far off schedule = stale trip label, not lateness
STATUS_STALE = "stale_trip_label"


def gtfs_seconds(hms):
    h, m, s = (int(x) for x in hms.split(":"))
    return h * 3600 + m * 60 + s


def service_day_zero(start_date):
    """Unix time of the service day's zero point for a YYYYMMDD date."""
    noon = datetime.strptime(start_date, "%Y%m%d").replace(hour=12, tzinfo=TZ)
    # Subtract in absolute seconds: datetime arithmetic on aware times in the
    # same zone is wall-clock arithmetic, which would ignore the DST shift.
    return noon.timestamp() - 12 * 3600


def scheduled_unix(start_date, hms):
    return service_day_zero(start_date) + gtfs_seconds(hms)


def flag_stale_trips(arrivals, stop_times, max_minutes=STALE_TRIP_MIN):
    """Mark every stop of a vehicle-trip whose median arrival is > max_minutes off schedule.

    The vehicle feed sometimes keeps showing a trip hours after it was scheduled
    (seen on 2026-11-27: a 3:16 pm trip still assigned to a bus at 12:17 am). The
    bus is driving *something*, but not that trip, so its arrivals can't be scored.
    A trip is judged as a whole, so one very late stop can't trigger this.

    Adds scheduled_time and late_s columns; changes status to STATUS_STALE.
    """
    sched = stop_times[["trip_id", "stop_sequence", "arrival_time"]].rename(
        columns={"arrival_time": "scheduled_hms"})
    sched = sched.assign(stop_sequence=sched.stop_sequence.astype(int))
    out = arrivals.merge(sched, on=["trip_id", "stop_sequence"], how="left")
    known = out.start_date.notna() & out.scheduled_hms.notna()
    out["scheduled_time"] = np.nan
    out.loc[known, "scheduled_time"] = [scheduled_unix(d, h) for d, h in
                                        zip(out.start_date[known], out.scheduled_hms[known])]
    out["late_s"] = out.arrival_time - out.scheduled_time
    keys = ["vehicle_id", "trip_id", "start_date"]
    med = out.groupby(keys, dropna=False).late_s.transform("median")
    stale = med.abs() > max_minutes * 60
    out.loc[stale, "status"] = STATUS_STALE
    out.loc[stale, "arrival_time"] = np.nan
    return out.drop(columns="scheduled_hms")
