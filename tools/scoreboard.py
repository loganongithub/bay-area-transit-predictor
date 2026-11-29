"""Scoreboard for one day, printed (no database needed).

Pipeline (all local; pull the data first with tools/sync.ps1 and tools/extract.py):
  vehicle positions --groundtruth--> actual arrivals
  trip updates      --------------->  official predictions  --scoring--> accuracy
  static schedule   --------------->  timetable "predictions" (baseline)

Usage (repo root):
  python tools/scoreboard.py 2026-11-27
  python tools/scoreboard.py 2026-11-27 --save     # also writes data/tables/{arrivals,scores_*}/<day>.parquet

To store results in Postgres instead, use: python -m pipeline.daily <day>
"""

import argparse
import os
import sys

import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from pipeline.daily import TABLES, compute_day, summarize_scores  # noqa: E402

NAMES = {"actransit": "AC Transit (official)", "timetable": "Timetable"}


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("day", help="UTC date of the extracted tables, YYYY-MM-DD")
    p.add_argument("--save", action="store_true")
    args = p.parse_args()

    try:
        r = compute_day(args.day)
    except FileNotFoundError as e:
        sys.exit(str(e))
    print("static schedule: %s" % r["static_zip"])
    print("ground truth: %d trip-stops, status %s" % (len(r["arrivals"]), r["arrivals"].status.value_counts().to_dict()))
    board = pd.DataFrame([summarize_scores(agg, r["trip_stops"][k], NAMES.get(k, k))
                          for k, agg in r["scores"].items()])
    print("\nCaltrans accuracy, 30 min before each arrival, same minutes for both:\n")
    print(board.to_string(index=False))

    if args.save:
        for name, df in [("arrivals", r["arrivals"])] + [("scores_" + k, v) for k, v in r["scores"].items()]:
            os.makedirs(os.path.join(TABLES, name), exist_ok=True)
            df.to_parquet(os.path.join(TABLES, name, args.day + ".parquet"))
        print("\nsaved arrivals and score counts under %s" % TABLES)


if __name__ == "__main__":
    main()
