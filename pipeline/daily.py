"""Daily job: infer one day's arrivals, score the predictors, load the results into Postgres.

  python -m pipeline.daily 2026-11-27                    # DATABASE_URL from env/.env
  python -m pipeline.daily 2026-11-27 --db postgresql://transit:transit@localhost:5432/transit
  python -m pipeline.daily --from-s3                     # yesterday (UTC), fetched from $S3_BUCKET
  python -m pipeline.daily --from-s3 2026-11-23..2026-11-28   # backfill a range, one day at a time

Inputs are the extracted Parquet tables (tools/extract.py) and the static GTFS zip,
under --data-dir (default $DATA_DIR or ./data). With --from-s3 the job downloads
and extracts the day itself, so it can run in a container with no laptop tools.
Rerunning a day replaces that day's rows in one transaction, so a crash halfway
never leaves a half-loaded day and a rerun never duplicates it.
"""

import argparse
import glob
import io
import os
import subprocess
import sys
import zipfile

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from groundtruth.arrivals import STATUS_OK, infer_all  # noqa: E402
from groundtruth.schedule import flag_stale_trips  # noqa: E402
from groundtruth.shapes import load_shapes  # noqa: E402
from scoring import caltrans  # noqa: E402

TABLES = os.path.join("data", "tables")
SCHEMA = os.path.join(os.path.dirname(__file__), "..", "db", "schema.sql")


# ---------- compute (no database) ----------

def static_zip_for(day, root=os.path.join("data", "raw", "static", "act")):
    """Newest archived AC Transit static schedule downloaded on or before `day`."""
    zips = sorted(glob.glob(os.path.join(root, "*", "*.zip")))
    usable = [z for z in zips if os.path.basename(os.path.dirname(z)) <= day] or zips
    if not usable:
        raise FileNotFoundError("no static schedule under %s (sync with -Feeds static)" % root)
    return usable[-1]


VEHICLE_COLUMNS = ["vehicle_id", "trip_id", "start_date", "position_timestamp", "latitude", "longitude"]


def read_table(feed, day, tables=TABLES, columns=None):
    path = os.path.join(tables, feed, day + ".parquet")
    if not os.path.exists(path):
        raise FileNotFoundError("missing %s; run tools/extract.py on data/raw/%s/%s" % (path, feed, day))
    return pd.read_parquet(path, columns=columns)


# Only the trip-update columns scoring uses (a full day has ~20 million rows).
TU_COLUMNS = ["received_utc", "trip_id", "start_date", "stop_sequence", "trip_update_timestamp",
              "feed_timestamp", "arrival_time", "departure_time", "trip_schedule_relationship",
              "stop_schedule_relationship"]
TU_BATCH_ROWS = 300_000   # ~0.9 GB peak for a full day; 1M rows peaks ~1.25 GB
# A trip-stop's bins are final once we're this far past its actual arrival: no later
# snapshot can add a new prediction for it. (Predictions only count if made before the
# arrival, and the feed's trip_update_timestamp lags receipt by at most ~1 h.)
FINALIZE_AFTER_S = 2 * 3600


def aggregate(bins, route_of):
    """Minute-bin counts per route and horizon: the rows of daily_scores."""
    m = bins[["trip_id", "minute_bin", "accurate", "early", "late", "complete", "error_min", "n_predictions"]]
    m = m.assign(route_id=m.trip_id.map(route_of).astype(object).fillna("?"))
    g = m.groupby(["route_id", "minute_bin"])
    out = g.agg(minutes=("accurate", "size"), accurate=("accurate", "sum"), early=("early", "sum"),
                late=("late", "sum"), complete=("complete", "sum"), sum_error_min=("error_min", "sum"),
                n_predictions=("n_predictions", "sum")).reset_index()
    ints = ["minute_bin", "minutes", "accurate", "early", "late", "complete", "n_predictions"]
    return out.astype({c: "int64" for c in ints})


def sum_aggregates(parts):
    """Add up aggregate() outputs (counts are additive: the reason we store counts)."""
    parts = [p for p in parts if len(p)]
    if not parts:
        return aggregate(caltrans.combine_bins([]), {})
    return pd.concat(parts).groupby(["route_id", "minute_bin"], as_index=False).sum()


def score_day(tu_path, arrivals, route_of, batch_rows=TU_BATCH_ROWS):
    """Score the official feed and the timetable for one day, streaming.

    A full day is ~20 million prediction rows and ~5 million minute bins: too much
    to hold at once on a small server. The Parquet file is in time order, so:
      1. read a chunk, score it, turn it into minute bins;
      2. merge with the still-open bins from earlier chunks (caltrans.combine_bins);
      3. bins whose trip-stop arrived over FINALIZE_AFTER_S before this chunk can't
         change any more: score the timetable on them, add both to the per-route
         counts, and drop them.
    Memory stays at a couple of hours of bins, whatever the day length.

    Returns ({predictor: aggregate counts}, {predictor: trip-stops scored}).
    """
    import pyarrow.parquet as pq
    arr_time = arrivals.dropna(subset=["arrival_time"])[caltrans.KEY + ["arrival_time"]]
    arr_time = arr_time.assign(stop_sequence=arr_time.stop_sequence.astype(int))
    arr_time = arr_time[~arr_time.duplicated(caltrans.KEY, keep=False)]
    scores = {"actransit": [], "timetable": []}
    trip_stops = {"actransit": 0, "timetable": 0}
    open_bins = caltrans.combine_bins([])

    def finalize(bins):
        if not len(bins):
            return
        sched = caltrans.score_predictions(caltrans.schedule_predictions(bins, arrivals), arrivals)
        for name, b in (("actransit", bins), ("timetable", caltrans.minute_bins(sched) if len(sched) else sched)):
            if len(b):
                scores[name].append(aggregate(b, route_of))
                trip_stops[name] += int(b.groupby(caltrans.KEY).ngroups)

    for batch in pq.ParquetFile(tu_path).iter_batches(batch_size=batch_rows, columns=TU_COLUMNS):
        df = batch.to_pandas()
        chunk_start = float(df.received_utc.min())
        scored = caltrans.score_predictions(caltrans.act_predictions(df), arrivals)
        del df
        parts = [open_bins] + ([caltrans.minute_bins(scored)] if len(scored) else [])
        open_bins = caltrans.combine_bins(parts)
        done_keys = arr_time[arr_time.arrival_time < chunk_start - FINALIZE_AFTER_S][caltrans.KEY]
        is_done = open_bins[caltrans.KEY].merge(done_keys, on=caltrans.KEY, how="left",
                                                indicator=True)["_merge"].eq("both").to_numpy()
        finalize(open_bins[is_done])
        open_bins = open_bins[~is_done].reset_index(drop=True)
    finalize(open_bins)
    return {k: sum_aggregates(v) for k, v in scores.items()}, trip_stops


def compute_day(day, tables=TABLES, static_zip=None, batch_rows=TU_BATCH_ROWS):
    """Everything the scoreboard and database need for one day.

    Returns the arrivals plus per-predictor score COUNTS by route and minute bin
    (the daily_scores rows), computed by streaming through the day's predictions.
    """
    zp = static_zip or static_zip_for(day)
    arrivals, route_of = day_arrivals(day, tables, zp)
    scores, trip_stops = score_day(tripupdates_path(day, tables), arrivals, route_of, batch_rows)
    return {"static_zip": zp, "arrivals": arrivals, "scores": scores, "trip_stops": trip_stops}


def day_arrivals(day, tables, static_zip):
    """Ground truth for one day: inferred arrivals (with route_id, scheduled_time) and trip -> route."""
    with zipfile.ZipFile(static_zip) as z:
        trips = pd.read_csv(io.BytesIO(z.read("trips.txt")), dtype=str, encoding="utf-8-sig")
        stop_times = pd.read_csv(io.BytesIO(z.read("stop_times.txt")), dtype=str, encoding="utf-8-sig",
                                 usecols=["trip_id", "stop_sequence", "stop_id", "arrival_time",
                                          "shape_dist_traveled"])
    vehicles = read_table("act_vehicles", day, tables, columns=VEHICLE_COLUMNS)
    arrivals = infer_all(vehicles, load_shapes(static_zip), trips, stop_times)
    del vehicles
    arrivals = flag_stale_trips(arrivals, stop_times)
    del stop_times
    route_of = dict(zip(trips.trip_id, trips.route_id))
    arrivals["route_id"] = arrivals.trip_id.map(route_of)
    return arrivals, route_of


def tripupdates_path(day, tables):
    p = os.path.join(tables, "act_tripupdates", day + ".parquet")
    if not os.path.exists(p):
        raise FileNotFoundError("missing %s; run tools/extract.py on data/raw/act_tripupdates/%s" % (p, day))
    return p


def summarize_scores(agg, trip_stops, name):
    """Headline numbers from aggregate counts (same fields as caltrans.summarize)."""
    n = int(agg.minutes.sum())
    pct = lambda c: round(100.0 * agg[c].sum() / n, 1) if n else float("nan")
    return {"predictor": name, "trip_stops": trip_stops, "minutes": n,
            "pct_accurate_minutes": pct("accurate"), "pct_early": pct("early"), "pct_late": pct("late"),
            "pct_complete_minutes": pct("complete"),
            "mean_error_min": round(agg.sum_error_min.sum() / n, 2) if n else float("nan"),
            "n_predictions": int(agg.n_predictions.sum())}


def arrival_rows(arrivals):
    """Rows for the arrivals table: only stops we actually inferred."""
    a = arrivals[(arrivals.status == STATUS_OK) & arrivals.start_date.notna()].copy()
    ts = lambda s: pd.to_datetime(s, unit="s", utc=True)
    return pd.DataFrame({
        "start_date": pd.to_datetime(a.start_date, format="%Y%m%d").dt.date,
        "trip_id": a.trip_id, "stop_sequence": a.stop_sequence.astype(int),
        "vehicle_id": a.vehicle_id, "stop_id": a.stop_id, "route_id": a.route_id,
        "arrival_time": ts(a.arrival_time),
        "scheduled_time": ts(a.scheduled_time),
        "gap_s": a.gap_s.astype(float)}).reset_index(drop=True)


# ---------- load (database) ----------

def code_version():
    v = os.environ.get("CODE_VERSION")
    if v:
        return v
    try:
        return subprocess.run(["git", "describe", "--always", "--dirty"], capture_output=True,
                              text=True, check=True).stdout.strip()
    except Exception:
        return "unknown"


def apply_schema(conn):
    with open(SCHEMA, encoding="utf-8") as f:
        conn.execute(f.read())


def _none(v):
    """NaN/NaT -> None so Postgres gets NULL."""
    return None if v is None or (not isinstance(v, str) and pd.isna(v)) else v


def copy_rows(cur, table, df, run_id, data_day):
    cols = list(df.columns) + ["run_id", "data_day"]
    with cur.copy("COPY %s (%s) FROM STDIN" % (table, ", ".join(cols))) as cp:
        for row in df.itertuples(index=False):
            cp.write_row([_none(v.item() if isinstance(v, np.generic) else v) for v in row] + [run_id, data_day])


def load_day(conn, day, result):
    """Replace one day's rows with `result` (from compute_day), atomically."""
    arr = arrival_rows(result["arrivals"])
    n_unknown = int((result["arrivals"].status != STATUS_OK).sum())
    with conn.transaction():
        cur = conn.cursor()
        cur.execute("DELETE FROM runs WHERE data_day = %s", (day,))   # cascades to the day's rows
        cur.execute("INSERT INTO runs (data_day, code_version, static_schedule) VALUES (%s, %s, %s) "
                    "RETURNING run_id", (day, code_version(), os.path.basename(result["static_zip"])))
        run_id = cur.fetchone()[0]
        # COPY is the fast bulk path but can't resolve conflicts, so stage into a temp table.
        # A trip that runs across UTC midnight shows up in two days' files; if both days
        # inferred the same stop, the newer run's value wins instead of failing the load.
        cur.execute("CREATE TEMP TABLE arrivals_in (LIKE arrivals INCLUDING DEFAULTS) ON COMMIT DROP")
        copy_rows(cur, "arrivals_in", arr, run_id, day)
        cols = list(arr.columns) + ["run_id", "data_day"]
        cur.execute("INSERT INTO arrivals (%s) SELECT %s FROM arrivals_in "
                    "ON CONFLICT (start_date, trip_id, stop_sequence, vehicle_id) DO UPDATE SET %s"
                    % (", ".join(cols), ", ".join(cols),
                       ", ".join("%s = EXCLUDED.%s" % (c, c) for c in cols if c not in
                                 ("start_date", "trip_id", "stop_sequence", "vehicle_id"))))
        for predictor, agg in result["scores"].items():
            agg = agg.assign(predictor=predictor)
            copy_rows(cur, "daily_scores", agg, run_id, day)
        cur.execute("UPDATE runs SET status = 'done', finished_at = now(), n_arrivals = %s, "
                    "n_unknown = %s WHERE run_id = %s", (len(arr), n_unknown, run_id))
    return run_id


def yesterday_utc():
    from datetime import datetime, timedelta, timezone
    return (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%d")


def prepare_from_s3(day, data_dir, bucket, region):
    """Download the day's snapshots + static schedules, then flatten them to Parquet."""
    from pipeline.s3fetch import DEFAULT_FEEDS, fetch_day
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
    import extract

    raw = os.path.join(data_dir, "raw")
    for prefix, (new, total) in fetch_day(day, bucket, raw, region=region).items():
        print("s3 %s: %d files (%d new)" % (prefix, total, new))
    for feed in DEFAULT_FEEDS:
        extract.extract_folder(os.path.join(raw, feed, day), os.path.join(data_dir, "tables"))


def expand_days(args):
    """Day arguments -> sorted list. Accepts single days and inclusive ranges A..B."""
    from datetime import date, timedelta
    days = set()
    for a in args:
        if ".." in a:
            lo, hi = (date.fromisoformat(x) for x in a.split(".."))
            if hi < lo:
                raise ValueError("empty range %s" % a)
            days.update((lo + timedelta(d)).isoformat() for d in range((hi - lo).days + 1))
        else:
            days.add(date.fromisoformat(a).isoformat())
    return sorted(days)


def remove_day_files(day, data_dir):
    """Delete a day's raw snapshots and tables (keeps static schedules), so a multi-day
    run in a small scratch volume only ever holds one day."""
    import shutil
    from pipeline.s3fetch import DEFAULT_FEEDS
    for feed in DEFAULT_FEEDS:
        shutil.rmtree(os.path.join(data_dir, "raw", feed, day), ignore_errors=True)
        try:
            os.remove(os.path.join(data_dir, "tables", feed, day + ".parquet"))
        except FileNotFoundError:
            pass


def report_loaded(day):
    """Heartbeat for the 'nightly job stopped' alarm: one CloudWatch datapoint per loaded day.

    Only when $METRICS_NAMESPACE is set (the cluster sets it; laptop runs don't). A
    failure here is a warning, never a failed load: the day is already in Postgres.
    """
    ns = os.environ.get("METRICS_NAMESPACE")
    if not ns:
        return
    try:
        import boto3
        boto3.client("cloudwatch", region_name=os.environ.get("AWS_DEFAULT_REGION", "us-east-2")).put_metric_data(
            Namespace=ns, MetricData=[{"MetricName": "DaysLoaded", "Value": 1, "Unit": "Count"}])
    except Exception as e:  # noqa: BLE001
        print("warning: could not report %s to CloudWatch: %s" % (day, e))


def connect_with_retry(url, attempts=8, wait_s=15, sleep=None):
    """Connect to Postgres, retrying for ~2 min. On the small server the cluster's DNS can
    restart while a big day is being computed; failing here would throw that work away."""
    import time

    import psycopg
    sleep = sleep or time.sleep
    for i in range(attempts):
        try:
            return psycopg.connect(url)
        except psycopg.OperationalError as e:
            if i == attempts - 1:
                raise
            print("database not reachable (%s); retrying in %d s" % (str(e).strip(), wait_s))
            sleep(wait_s)


def run_day(day, url, data_dir, s3=None):
    """Fetch (optionally), score and load one day. s3 = (bucket, region) or None."""
    if s3:
        prepare_from_s3(day, data_dir, *s3)
    try:
        result = compute_day(day, os.path.join(data_dir, "tables"),
                             static_zip_for(day, os.path.join(data_dir, "raw", "static", "act")))
    finally:
        if s3:
            remove_day_files(day, data_dir)
    with connect_with_retry(url) as conn:
        apply_schema(conn)
        conn.commit()
        run_id = load_day(conn, day, result)
        rows = conn.execute("SELECT predictor, minutes, pct_accurate, pct_early, pct_late, mean_error_min "
                            "FROM scoreboard WHERE data_day = %s ORDER BY pct_accurate DESC", (day,)).fetchall()
    print("run %d loaded %s" % (run_id, day))
    for r in rows:
        print("  %-10s %7d minutes  %5.1f%% accurate  %4.1f%% early  %4.1f%% late  mean error %+.2f min" % r)
    report_loaded(day)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("days", nargs="*", help="UTC dates YYYY-MM-DD or ranges A..B (default: yesterday)")
    p.add_argument("--db", default=None, help="Postgres URL (default: $DATABASE_URL)")
    p.add_argument("--data-dir", default=os.environ.get("DATA_DIR", "data"),
                   help="holds raw/ and tables/ (default: $DATA_DIR or ./data)")
    p.add_argument("--from-s3", action="store_true",
                   help="download each day from $S3_BUCKET and extract it first (deleted after scoring)")
    args = p.parse_args()
    try:
        days = expand_days(args.days) if args.days else [yesterday_utc()]
    except ValueError as e:
        sys.exit("bad day argument: %s" % e)

    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "logger"))
    from logger import load_dotenv  # noqa: E402
    load_dotenv()
    url = args.db or os.environ.get("DATABASE_URL")
    if not url:
        sys.exit("set DATABASE_URL (in .env) or pass --db")
    s3 = None
    if args.from_s3:
        bucket = os.environ.get("S3_BUCKET")
        if not bucket:
            sys.exit("--from-s3 needs S3_BUCKET")
        s3 = (bucket, os.environ.get("AWS_DEFAULT_REGION", "us-east-2"))

    # One bad day (e.g. a gap in the archive) shouldn't stop a backfill; the exit code still says so.
    failed = []
    for day in days:
        try:
            run_day(day, url, args.data_dir, s3)
        except Exception as e:  # noqa: BLE001
            print("FAILED %s: %s: %s" % (day, type(e).__name__, e))
            failed.append(day)
    if failed:
        sys.exit("failed days: %s" % ", ".join(failed))


if __name__ == "__main__":
    main()
