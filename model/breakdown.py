"""Where does a model help or hurt? Per-route and per-horizon breakdown against AC Transit.

Fits the model once on the training days, then for each test day scores AC Transit and
the model on the same minute bins (as bench.run does) and splits the result:
  - by route: true-lead accuracy, mean absolute error, early and late, for both
  - by minute before the real arrival (minute_bin)
  - the model's "too early" misses: how many AC Transit also had, how early, and how
    many happen in the last 5 minutes
Per-route and per-horizon tables are also written as CSV to --out.

  python -m model.breakdown --train 2026-11-27..2026-12-02 --test 2026-12-03 2026-12-04
"""

import argparse
import os

import pandas as pd

from bench import models
from bench.dataset import BENCH_DIR, load_days
from bench.run import check_split, features, load_model, predict_checked, score_bins
from pipeline.daily import expand_days
from scoring import caltrans

BIG_ROUTE_MIN = 20000                       # routes with at least this many minutes in the day
SHOW_BINS = [1, 2, 3, 5, 10, 15, 20, 25, 30]


def stats(bins, by):
    """Per-group minutes, true-lead accuracy %, mean absolute error, early % and late %."""
    b = bins.assign(true_acc=caltrans.is_accurate(bins.error_min, bins.error_min + bins.t_min),
                    abs_err=bins.error_min.abs())
    g = b.groupby(by)
    return pd.DataFrame({"minutes": g.size(),
                         "trueT_%": 100 * g.true_acc.mean(),
                         "mae": g.abs_err.mean(),
                         "early_%": 100 * g.early.mean(),
                         "late_%": 100 * g.late.mean()})


def compare(ac, model, by):
    """Side-by-side stats for AC Transit and the model, plus the model's gains."""
    t = pd.concat({"ac": stats(ac, by), "model": stats(model, by)}, axis=1)
    t[("d", "trueT_pts")] = t[("model", "trueT_%")] - t[("ac", "trueT_%")]
    t[("d", "mae_min")] = t[("model", "mae")] - t[("ac", "mae")]
    return t


def early_misses(ac, model):
    """The model's early misses: count, share also early under AC Transit, median minutes early,
    share made 5 minutes or less before arrival."""
    key = caltrans.KEY + ["minute_bin"]
    e = model.merge(ac[key + ["early"]], on=key, suffixes=("", "_ac"))
    me = e[e.early]
    return {"n": len(me), "also_early_ac_%": 100 * me.early_ac.mean(),
            "median_min_early": -me.error_min.median(), "within_5min_%": 100 * (me.minute_bin <= 5).mean()}


def breakdown_day(model, test):
    X = features(test)
    routes = test[caltrans.KEY + ["route_id"]].drop_duplicates(caltrans.KEY)
    ac = score_bins(test, predict_checked(models.ACTransit(), X, "AC Transit")).merge(routes, on=caltrans.KEY)
    mo = score_bins(test, predict_checked(model, X, "model")).merge(routes, on=caltrans.KEY)
    return (compare(ac, mo, "route_id").sort_values(("ac", "minutes"), ascending=False),
            compare(ac, mo, "minute_bin"), early_misses(ac, mo))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--train", nargs="+", required=True, help="days or ranges A..B")
    p.add_argument("--test", nargs="+", required=True, help="days or ranges A..B; each is reported separately")
    p.add_argument("--model", default="model.models:BoostedGated", help="module:Class")
    p.add_argument("--bench-dir", default=BENCH_DIR)
    p.add_argument("--out", default=os.path.join("data", "breakdown"), help="folder for the CSV tables")
    args = p.parse_args()
    train_days, test_days = expand_days(args.train), expand_days(args.test)
    check_split(train_days, test_days)
    os.makedirs(args.out, exist_ok=True)

    model = load_model(args.model).fit(load_days(train_days, args.bench_dir))
    for day in test_days:
        routes, horizons, early = breakdown_day(model, load_days([day], args.bench_dir))
        routes.to_csv(os.path.join(args.out, "routes-%s.csv" % day))
        horizons.to_csv(os.path.join(args.out, "horizon-%s.csv" % day))

        gain, worse = routes[("d", "trueT_pts")], routes[("d", "trueT_pts")] < 0
        big = routes[routes[("ac", "minutes")] >= BIG_ROUTE_MIN]
        print("\n=== %s: %d routes, %d with >= %d minutes" % (day, len(routes), len(big), BIG_ROUTE_MIN))
        print("model worse than AC Transit on true-lead: %d routes (%.1f%% of minutes); worse on MAE: %d routes"
              % (worse.sum(), 100 * routes.loc[worse, ("ac", "minutes")].sum() / routes[("ac", "minutes")].sum(),
                 (routes[("d", "mae_min")] > 0).sum()))
        print("true-lead gain per big route: min %.1f  median %.1f  max %.1f"
              % tuple(big[("d", "trueT_pts")].quantile([0, .5, 1])))
        cols = [("ac", "minutes"), ("ac", "trueT_%"), ("model", "trueT_%"), ("ac", "mae"), ("model", "mae"),
                ("ac", "early_%"), ("model", "early_%"), ("d", "trueT_pts")]
        with pd.option_context("display.width", 220, "display.float_format", "{:.2f}".format):
            print("-- smallest gains (big routes)"); print(big[cols].sort_values(("d", "trueT_pts")).head(5))
            print("-- largest gains (big routes)"); print(big[cols].sort_values(("d", "trueT_pts")).tail(5))
            print("-- by minute before arrival")
            print(horizons.loc[[b for b in SHOW_BINS if b in horizons.index],
                               [("ac", "early_%"), ("model", "early_%"), ("ac", "late_%"), ("model", "late_%"),
                                ("ac", "trueT_%"), ("model", "trueT_%")]])
        print("-- model early misses: %(n)d; also early under AC Transit: %(also_early_ac_%).1f%%; "
              "median %(median_min_early).2f min early; made <= 5 min before arrival: %(within_5min_%).1f%%" % early)


if __name__ == "__main__":
    main()
