"""Score arrival predictions the way Caltrans does (analysis.dds.dot.ca.gov/rt_stop_metrics).

A prediction says "the bus will reach stop S at time P"; it was made at time M.
Once we know the actual arrival A (groundtruth/), it gets:
  T     = (P - M) minutes      how far ahead it was predicting ("time to prediction")
  error = (A - P) minutes      positive = bus came later than predicted
  accurate  if  -ln(T + 1.3) < error < ln(T + 1.5)

The band is lopsided on purpose: a bus arriving EARLY (negative error) makes a
rider miss it, so less earliness is tolerated, and it narrows as the arrival
gets close (at T=0 it is -16 s to +24 s; at T=30 it is about +-3.4 min).

Each trip-stop is judged over the 30 minutes before its actual arrival, in
one-minute bins (bin k holds predictions made between k and k-1 minutes before
A). A bin is:
  complete  if it holds >= 2 distinct predictions (Caltrans' completeness)
  accurate  if the latest prediction in it is accurate (what a rider checking
            at the end of that minute would have seen)
Headline number: share of bins (with at least one prediction) that are accurate.

Caltrans describes overlapping 2-minute windows starting a minute apart; we use
plain 1-minute bins (see DECISIONS.md). The band itself is exactly theirs.
"""

import numpy as np
import pandas as pd

HORIZON_MIN = 30
KEY = ["trip_id", "start_date", "stop_sequence"]


def band(t_min):
    """(lower, upper) accuracy bounds in minutes for a prediction T minutes ahead."""
    t = np.maximum(np.asarray(t_min, dtype=float), 0.0)  # a prediction for the past is judged as T=0
    return -np.log(t + 1.3), np.log(t + 1.5)


def is_accurate(error_min, t_min):
    lo, hi = band(t_min)
    e = np.asarray(error_min, dtype=float)
    return (lo < e) & (e < hi)


def act_predictions(tripupdates):
    """Distinct predictions from an extracted trip-updates table.

    The feed is polled every 30 s, but a trip's prediction only counts once per
    trip_update_timestamp (polling the same unchanged prediction twice isn't two
    predictions). Skipped stops and canceled trips predict no arrival.
    """
    u = tripupdates
    u = u[(u.trip_schedule_relationship != "CANCELED") & (u.stop_schedule_relationship != "SKIPPED")]
    pred = u.arrival_time.fillna(u.departure_time)
    made = u.trip_update_timestamp.fillna(u.feed_timestamp)
    p = pd.DataFrame({"trip_id": u.trip_id, "start_date": u.start_date,
                      "stop_sequence": u.stop_sequence, "made_at": made.astype(float),
                      "predicted_time": pred.astype(float)})
    p = p.dropna()
    p["stop_sequence"] = p.stop_sequence.astype(int)
    return p.drop_duplicates(KEY + ["made_at"], keep="last").reset_index(drop=True)


def score_predictions(predictions, arrivals, horizon_min=HORIZON_MIN):
    """One row per prediction made within horizon_min before a known actual arrival.

    arrivals: groundtruth output with trip_id, start_date, stop_sequence, arrival_time (NaN = unknown).
    A trip-stop seen with two different actual arrivals (two vehicles on one trip) is dropped
    rather than guessed.
    """
    a = arrivals.dropna(subset=["arrival_time"])[KEY + ["arrival_time"]]
    a = a.assign(stop_sequence=a.stop_sequence.astype(int))
    a = a[~a.duplicated(KEY, keep=False)]
    s = predictions.merge(a, on=KEY, how="inner")
    lead_s = s.arrival_time - s.made_at
    s = s[(lead_s > 0) & (lead_s <= horizon_min * 60)].copy()
    s["minute_bin"] = np.ceil((s.arrival_time - s.made_at) / 60).astype(int)   # 1..horizon
    s["t_min"] = (s.predicted_time - s.made_at) / 60
    s["error_min"] = (s.arrival_time - s.predicted_time) / 60
    s["accurate"] = is_accurate(s.error_min, s.t_min)
    lo, hi = band(s.t_min)
    s["early"] = s.error_min <= lo     # bus came before the band: rider misses it
    s["late"] = s.error_min >= hi
    return s.reset_index(drop=True)


BIN_LAST = ["made_at", "predicted_time", "t_min", "error_min", "accurate", "early", "late"]


def minute_bins(scored):
    """Collapse scored predictions to one row per trip-stop-minute bin.

    The bin keeps its latest prediction (made_at, predicted_time, error, verdict),
    how many predictions it held, and when the first one was made (needed to merge
    bins computed from consecutive chunks of a day; see combine_bins).
    """
    s = scored.sort_values("made_at")
    g = s.groupby(KEY + ["minute_bin"], sort=False)
    out = g[BIN_LAST].last()
    out["n_predictions"] = g.size()
    out["first_made_at"] = g.made_at.min()
    out["complete"] = out.n_predictions >= 2
    return out.reset_index()


def combine_bins(parts):
    """Merge minute bins computed from consecutive, time-ordered chunks of one day.

    A full day is ~20 million prediction rows, too many to score in memory at once,
    so the day is scored chunk by chunk and the per-chunk bins merged here:
      - the latest prediction is the one from the chunk with the latest made_at;
      - counts add up, except that the same unchanged prediction polled on both
        sides of a chunk boundary would be counted twice: when one part's first
        prediction has the same made_at as the previous part's last, subtract one.
    """
    parts = [p for p in parts if len(p)]
    if not parts:
        return minute_bins(pd.DataFrame(columns=KEY + ["minute_bin"] + BIN_LAST))
    b = pd.concat(parts, ignore_index=True).sort_values(KEY + ["minute_bin", "first_made_at"])
    keys = KEY + ["minute_bin"]
    prev_last = b.groupby(keys, sort=False).made_at.shift()
    b["dup"] = (b.first_made_at == prev_last).astype(int)
    g = b.sort_values(keys + ["made_at"]).groupby(keys, sort=False)
    out = g[BIN_LAST].last()
    out["n_predictions"] = g.n_predictions.sum() - g.dup.sum()
    out["first_made_at"] = g.first_made_at.min()
    out["complete"] = out.n_predictions >= 2
    return out.reset_index()


def summarize(bins, name):
    """Headline numbers from minute bins (minute_bins / combine_bins output)."""
    m = bins
    return {
        "predictor": name,
        "trip_stops": int(m.groupby(KEY).ngroups) if len(m) else 0,
        "minutes": len(m),
        "pct_accurate_minutes": round(100 * m.accurate.mean(), 1) if len(m) else np.nan,
        "pct_early": round(100 * m.early.mean(), 1) if len(m) else np.nan,
        "pct_late": round(100 * m.late.mean(), 1) if len(m) else np.nan,
        "pct_complete_minutes": round(100 * m.complete.mean(), 1) if len(m) else np.nan,
        "mean_error_min": round(m.error_min.mean(), 2) if len(m) else np.nan,
        "n_predictions": int(m.n_predictions.sum()) if len(m) else 0,
    }


def schedule_predictions(bins, arrivals):
    """The timetable as a "predictor", on exactly the bins the official feed was scored on.

    For each bin the feed had a prediction in, the schedule "predicts" the
    scheduled time, made at the same moment the feed's latest prediction was.
    Needs arrivals with scheduled_time (groundtruth.schedule.flag_stale_trips adds it).
    """
    sched = arrivals.dropna(subset=["scheduled_time"])[KEY + ["scheduled_time"]]
    sched = sched.assign(stop_sequence=sched.stop_sequence.astype(int)).drop_duplicates(KEY)
    return bins[KEY + ["made_at"]].merge(sched, on=KEY).rename(columns={"scheduled_time": "predicted_time"})
