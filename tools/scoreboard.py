"""First scoreboard: how accurate were AC Transit's predictions on one day?

Pipeline (all local; pull the data first with tools/sync.ps1 and tools/extract.py):
  vehicle positions --groundtruth--> actual arrivals
  trip updates      --------------->  official predictions  --scoring--> accuracy
  static schedule   --------------->  timetable "predictions" (baseline)

Usage (repo root):
  python tools/scoreboard.py 2026-11-27
  python tools/scoreboard.py 2026-11-27 --save     # also writes data/tables/{arrivals,scored}/<day>.parquet
"""

import argparse
import glob
import io
import os
import sys
import zipfile

import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from groundtruth.arrivals import infer_all  # noqa: E402
from groundtruth.schedule import flag_stale_trips  # noqa: E402
from groundtruth.shapes import load_shapes  # noqa: E402
from scoring import caltrans  # noqa: E402

TABLES = os.path.join("data", "tables")


def static_zip_for(day):
    """Newest archived AC Transit static schedule downloaded on or before `day`."""
    zips = sorted(glob.glob(os.path.join("data", "raw", "static", "act", "*", "*.zip")))
    usable = [z for z in zips if os.path.basename(os.path.dirname(z)) <= day] or zips
    if not usable:
        sys.exit("no static schedule; run: tools/sync.ps1 -Day %s -Feeds static" % day)
    return usable[-1]


def read_table(feed, day):
    path = os.path.join(TABLES, feed, day + ".parquet")
    if not os.path.exists(path):
        sys.exit("missing %s; run tools/extract.py on data/raw/%s/%s" % (path, feed, day))
    return pd.read_parquet(path)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("day", help="UTC date of the extracted tables, YYYY-MM-DD")
    p.add_argument("--save", action="store_true")
    args = p.parse_args()

    zp = static_zip_for(args.day)
    with zipfile.ZipFile(zp) as z:
        rd = lambda n: pd.read_csv(io.BytesIO(z.read(n)), dtype=str, encoding="utf-8-sig")
        trips, stop_times = rd("trips.txt"), rd("stop_times.txt")
    shapes = load_shapes(zp)
    print("static schedule: %s" % zp)

    arrivals = infer_all(read_table("act_vehicles", args.day), shapes, trips, stop_times)
    arrivals = flag_stale_trips(arrivals, stop_times)
    print("ground truth: %d trip-stops, status %s" % (len(arrivals), arrivals.status.value_counts().to_dict()))

    preds = caltrans.act_predictions(read_table("act_tripupdates", args.day))
    act = caltrans.score_predictions(preds, arrivals)
    sched = caltrans.score_predictions(caltrans.schedule_predictions(act, arrivals), arrivals)
    board = pd.DataFrame([caltrans.summarize(act, "AC Transit (official)"),
                          caltrans.summarize(sched, "Timetable")])
    print("\nCaltrans accuracy, 30 min before each arrival, same minutes for both:\n")
    print(board.to_string(index=False))

    if args.save:
        for name, df in (("arrivals", arrivals), ("scored", act)):
            os.makedirs(os.path.join(TABLES, name), exist_ok=True)
            df.to_parquet(os.path.join(TABLES, name, args.day + ".parquet"))
        print("\nsaved arrivals and scored predictions under %s" % TABLES)


if __name__ == "__main__":
    main()
