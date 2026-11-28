"""Infer when a bus actually arrived at each stop, from its GPS pings.

Definition (docs/ground-truth.md): a bus arrives at a stop when its distance
along the route first reaches stop_distance - R_M. Pings are ~30 s apart, so
that moment almost never has a ping of its own; it is estimated from the last
ping before the point and the first ping after it, assuming steady speed in
between.

Steps for one vehicle on one trip:
  1. track  - snap each ping to the trip's shape, searching only near where
              the bus was a moment ago (avoids snapping to the wrong pass of a
              street the route uses twice); drop pings far off the route.
  2. cross  - for each stop, find the pair of pings that brackets the arrival
              point and interpolate the time.
  3. judge  - refuse to guess when the bracketing pings are too far apart in
              time, or when the bus was already past the stop at our first ping.
"""

import numpy as np
import pandas as pd

R_M = 25.0             # arrival radius along the route (about GPS error)
OFF_ROUTE_M = 50.0     # pings farther than this from the shape are not on the route
MAX_GAP_S = 90.0       # don't interpolate across a longer gap between pings
MAX_SPEED_MPS = 30.0   # ~67 mph; bounds how far ahead the next ping can be
BACK_TOL_M = 30.0      # GPS jitter allowed backwards along the route

STATUS_OK = "ok"
STATUS_GAP = "gap_too_long"          # bracketing pings too far apart in time
STATUS_BEFORE = "before_first_ping"  # bus already past the stop when first seen
STATUS_NOT_REACHED = "not_reached"   # trip ended (or data stopped) before the stop


def track(shape, times, lats, lons):
    """Snap pings to the shape in time order.

    Returns a DataFrame with time, along (m), offset (m) and on_route (bool),
    one row per input ping. Pings off the route keep their row but don't
    move the tracker.
    """
    order = np.argsort(times, kind="stable")
    rows, prev_t, prev_d = [], None, None
    for i in order:
        t, la, lo = float(times[i]), float(lats[i]), float(lons[i])
        if prev_d is None:
            d, off = shape.project(la, lo)
        else:
            reach = MAX_SPEED_MPS * max(t - prev_t, 0.0) + R_M
            lo_d = max(prev_d - BACK_TOL_M, 0.0)
            hi_d = min(prev_d + reach, shape.length)
            d, off = shape.project(la, lo, min_dist=lo_d, max_dist=max(hi_d, lo_d))
        on = off <= OFF_ROUTE_M
        if on:
            # Never let the tracker move backwards: a bus doesn't reverse along its route,
            # so small backward steps are GPS jitter.
            d = d if prev_d is None else max(d, prev_d)
            prev_t, prev_d = t, d
        rows.append((t, d, off, on))
    return pd.DataFrame(rows, columns=["time", "along", "offset", "on_route"])


def crossings(track_df, stops):
    """Arrival time at each stop from a tracked trip.

    stops: DataFrame with stop_sequence, stop_id, stop_dist (meters along the shape).
    Returns stops plus arrival_time (unix s, NaN if unknown), gap_s, status.
    """
    p = track_df[track_df.on_route].sort_values("time")
    t, d = p.time.to_numpy(), p.along.to_numpy()
    out = []
    for s in stops.itertuples(index=False):
        target = max(s.stop_dist - R_M, 0.0)
        res = {"arrival_time": np.nan, "gap_s": np.nan}
        if len(d) == 0 or d[-1] < target:
            res["status"] = STATUS_NOT_REACHED
        elif d[0] >= target:
            res["status"] = STATUS_BEFORE
        else:
            j = int(np.argmax(d >= target))     # first ping at/after the arrival point
            i = j - 1                           # last ping before it (d[i] < target)
            gap = t[j] - t[i]
            res["gap_s"] = gap
            if gap > MAX_GAP_S:
                res["status"] = STATUS_GAP
            else:
                frac = (target - d[i]) / (d[j] - d[i])
                res["arrival_time"] = t[i] + frac * gap
                res["status"] = STATUS_OK
        out.append(res)
    return pd.concat([stops.reset_index(drop=True), pd.DataFrame(out)], axis=1)


def infer_trip(shape, stops, times, lats, lons):
    return crossings(track(shape, times, lats, lons), stops)


def infer_all(vehicles, shapes, trips, stop_times):
    """Arrival table for every (vehicle, trip, service date) in a vehicle-positions table.

    vehicles:   rows from tools/extract.py (needs vehicle_id, trip_id, start_date,
                latitude, longitude, position_timestamp)
    shapes:     {shape_id: Shape}
    trips:      static trips.txt (trip_id, shape_id)
    stop_times: static stop_times.txt (trip_id, stop_sequence, stop_id, shape_dist_traveled)
    """
    v = vehicles.dropna(subset=["trip_id", "position_timestamp", "latitude", "longitude"])
    v = v.drop_duplicates(["vehicle_id", "trip_id", "start_date", "position_timestamp"])
    shape_of = dict(zip(trips.trip_id, trips.shape_id))
    st = stop_times.assign(stop_sequence=stop_times.stop_sequence.astype(int),
                           stop_dist=stop_times.shape_dist_traveled.astype(float))
    stops_of = {tid: g.sort_values("stop_sequence")[["stop_sequence", "stop_id", "stop_dist"]]
                for tid, g in st[st.trip_id.isin(set(v.trip_id))].groupby("trip_id")}
    parts = []
    for (veh, tid, sdate), g in v.groupby(["vehicle_id", "trip_id", "start_date"], dropna=False):
        sid = shape_of.get(tid)
        if sid not in shapes or tid not in stops_of:
            continue
        res = infer_trip(shapes[sid], stops_of[tid], g.position_timestamp.to_numpy(dtype=float),
                         g.latitude.to_numpy(dtype=float), g.longitude.to_numpy(dtype=float))
        parts.append(res.assign(vehicle_id=veh, trip_id=tid, start_date=sdate, n_pings=len(g)))
    if not parts:
        return pd.DataFrame()
    return pd.concat(parts, ignore_index=True)
