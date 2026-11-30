"""Build the bench's example table for a day: one row per AC Transit prediction that
the scoreboard scores (made within 30 min before a known actual arrival).

  python -m bench.dataset 2026-11-28 2026-11-29            # from data/tables (extracted already)
  python -m bench.dataset --from-s3 2026-11-28..2026-12-04  # download + extract each day first

Writes data/bench/<day>.parquet with columns:
  trip_id, start_date, stop_sequence   which trip-stop (caltrans.KEY)
  route_id, stop_id, vehicle_id        static/vehicle context
  made_at                              when AC Transit made the prediction (unix s)
  act_predicted                        AC Transit's predicted arrival (unix s)
  scheduled_time                       timetable arrival (unix s)
  arrival_time                         ground truth: the LABEL (unix s); models never see it at predict time

Rows are exactly the predictions the nightly scoreboard counts, so scoring the
act_predicted column here reproduces the scoreboard's AC Transit number.
"""

import argparse
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from pipeline import daily  # noqa: E402
from scoring import caltrans  # noqa: E402

BENCH_DIR = os.path.join("data", "bench")
COLUMNS = caltrans.KEY + ["route_id", "stop_id", "vehicle_id", "made_at", "act_predicted",
                          "scheduled_time", "arrival_time"]


def build_examples(tu_path, arrivals, batch_rows=daily.TU_BATCH_ROWS):
    """Stream a day's trip updates and keep the scored predictions with their context."""
    import pyarrow.parquet as pq
    ctx = arrivals.dropna(subset=["arrival_time"])
    ctx = ctx.assign(stop_sequence=ctx.stop_sequence.astype(int))
    ctx = ctx[~ctx.duplicated(caltrans.KEY, keep=False)]     # same rule as score_predictions
    ctx = ctx[caltrans.KEY + ["route_id", "stop_id", "vehicle_id", "scheduled_time", "arrival_time"]]
    parts = []
    for batch in pq.ParquetFile(tu_path).iter_batches(batch_size=batch_rows, columns=daily.TU_COLUMNS):
        s = caltrans.score_predictions(caltrans.act_predictions(batch.to_pandas()), ctx)
        parts.append(s[caltrans.KEY + ["made_at", "predicted_time"]])
    if not parts:
        return pd.DataFrame(columns=COLUMNS)
    ex = pd.concat(parts, ignore_index=True)
    # The same prediction can be polled on both sides of a batch boundary: count it once.
    ex = ex.drop_duplicates(caltrans.KEY + ["made_at"], keep="last")
    ex = ex.rename(columns={"predicted_time": "act_predicted"}).merge(ctx, on=caltrans.KEY, how="inner")
    ex = ex.sort_values(["made_at"] + caltrans.KEY, kind="stable").reset_index(drop=True)
    ex["stop_sequence"] = ex.stop_sequence.astype("int32")
    for c in ("route_id", "stop_id"):
        ex[c] = ex[c].astype("category")
    return ex[COLUMNS]


def build_day(day, data_dir="data", out_dir=None):
    tables = os.path.join(data_dir, "tables")
    zp = daily.static_zip_for(day, os.path.join(data_dir, "raw", "static", "act"))
    arrivals, _ = daily.day_arrivals(day, tables, zp)
    ex = build_examples(daily.tripupdates_path(day, tables), arrivals)
    out_dir = out_dir or os.path.join(data_dir, "bench")
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, day + ".parquet")
    ex.to_parquet(path + ".part", index=False)
    os.replace(path + ".part", path)
    return path, len(ex)


def load_days(days, bench_dir=BENCH_DIR):
    """Concatenate example tables; adds a `day` column."""
    frames = []
    for d in days:
        p = os.path.join(bench_dir, d + ".parquet")
        if not os.path.exists(p):
            raise FileNotFoundError("missing %s; run: python -m bench.dataset --from-s3 %s" % (p, d))
        frames.append(pd.read_parquet(p).assign(day=d))
    df = pd.concat(frames, ignore_index=True)
    for c in ("route_id", "stop_id"):
        df[c] = df[c].astype(str).astype("category")
    return df


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("days", nargs="+", help="UTC dates YYYY-MM-DD or ranges A..B")
    p.add_argument("--data-dir", default=os.environ.get("DATA_DIR", "data"))
    p.add_argument("--from-s3", action="store_true", help="download and extract each day first")
    p.add_argument("--keep-raw", action="store_true", help="with --from-s3: keep the day's raw files and tables")
    args = p.parse_args()
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "logger"))
    from logger import load_dotenv  # noqa: E402
    load_dotenv()
    bucket = os.environ.get("S3_BUCKET")
    if args.from_s3 and not bucket:
        sys.exit("--from-s3 needs S3_BUCKET (in .env or the environment)")
    for day in daily.expand_days(args.days):
        if args.from_s3:
            daily.prepare_from_s3(day, args.data_dir, bucket, os.environ.get("AWS_DEFAULT_REGION", "us-east-2"))
        try:
            path, n = build_day(day, args.data_dir)
        finally:
            if args.from_s3 and not args.keep_raw:
                daily.remove_day_files(day, args.data_dir)
        print("%s: %d examples -> %s" % (day, n, path))


if __name__ == "__main__":
    main()
