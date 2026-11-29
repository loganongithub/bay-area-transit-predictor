"""Daily job: infer one day's arrivals, score the predictors, load the results into Postgres.

  python -m pipeline.daily 2026-11-27                    # DATABASE_URL from env/.env
  python -m pipeline.daily 2026-11-27 --db postgresql://transit:transit@localhost:5432/transit
  python -m pipeline.daily --from-s3                     # yesterday (UTC), fetched from $S3_BUCKET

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


def read_table(feed, day, tables=TABLES):
    path = os.path.join(tables, feed, day + ".parquet")
    if not os.path.exists(path):
        raise FileNotFoundError("missing %s; run tools/extract.py on data/raw/%s/%s" % (path, feed, day))
    return pd.read_parquet(path)


def compute_day(day, tables=TABLES, static_zip=None):
    """Everything the scoreboard needs for one day, as DataFrames."""
    zp = static_zip or static_zip_for(day)
    with zipfile.ZipFile(zp) as z:
        rd = lambda n: pd.read_csv(io.BytesIO(z.read(n)), dtype=str, encoding="utf-8-sig")
        trips, stop_times = rd("trips.txt"), rd("stop_times.txt")
    arrivals = infer_all(read_table("act_vehicles", day, tables), load_shapes(zp), trips, stop_times)
    arrivals = flag_stale_trips(arrivals, stop_times)
    route_of = dict(zip(trips.trip_id, trips.route_id))
    arrivals["route_id"] = arrivals.trip_id.map(route_of)

    preds = caltrans.act_predictions(read_table("act_tripupdates", day, tables))
    act = caltrans.score_predictions(preds, arrivals)
    sched = caltrans.score_predictions(caltrans.schedule_predictions(act, arrivals), arrivals)
    return {"static_zip": zp, "arrivals": arrivals, "route_of": route_of,
            "scored": {"actransit": act, "timetable": sched}}


def aggregate(scored, route_of):
    """Minute-bin counts per route and horizon: the rows of daily_scores."""
    m = caltrans.minute_bins(scored)
    m["route_id"] = m.trip_id.map(route_of).fillna("?")
    g = m.groupby(["route_id", "minute_bin"])
    out = g.agg(minutes=("accurate", "size"), accurate=("accurate", "sum"), early=("early", "sum"),
                late=("late", "sum"), complete=("complete", "sum"), sum_error_min=("error_min", "sum"),
                n_predictions=("n_predictions", "sum")).reset_index()
    ints = ["minute_bin", "minutes", "accurate", "early", "late", "complete", "n_predictions"]
    return out.astype({c: "int64" for c in ints})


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
        for predictor, scored in result["scored"].items():
            agg = aggregate(scored, result["route_of"]).assign(predictor=predictor)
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


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("day", nargs="?", default=None, help="UTC date YYYY-MM-DD (default: yesterday)")
    p.add_argument("--db", default=None, help="Postgres URL (default: $DATABASE_URL)")
    p.add_argument("--data-dir", default=os.environ.get("DATA_DIR", "data"),
                   help="holds raw/ and tables/ (default: $DATA_DIR or ./data)")
    p.add_argument("--from-s3", action="store_true",
                   help="download the day from $S3_BUCKET and extract it first")
    args = p.parse_args()
    day = args.day or yesterday_utc()

    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "logger"))
    from logger import load_dotenv  # noqa: E402
    load_dotenv()
    url = args.db or os.environ.get("DATABASE_URL")
    if not url:
        sys.exit("set DATABASE_URL (in .env) or pass --db")

    if args.from_s3:
        bucket = os.environ.get("S3_BUCKET")
        if not bucket:
            sys.exit("--from-s3 needs S3_BUCKET")
        prepare_from_s3(day, args.data_dir, bucket, os.environ.get("AWS_DEFAULT_REGION", "us-east-2"))

    import psycopg
    result = compute_day(day, os.path.join(args.data_dir, "tables"),
                         static_zip_for(day, os.path.join(args.data_dir, "raw", "static", "act")))
    with psycopg.connect(url) as conn:
        apply_schema(conn)
        conn.commit()
        run_id = load_day(conn, day, result)
        rows = conn.execute("SELECT predictor, minutes, pct_accurate, pct_early, pct_late, mean_error_min "
                            "FROM scoreboard WHERE data_day = %s ORDER BY pct_accurate DESC", (day,)).fetchall()
    print("run %d loaded %s" % (run_id, day))
    for r in rows:
        print("  %-10s %7d minutes  %5.1f%% accurate  %4.1f%% early  %4.1f%% late  mean error %+.2f min" % r)


if __name__ == "__main__":
    main()
