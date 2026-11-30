"""Model piece 1: the shift the Caltrans band rewards most.

The median error is the shift that makes predictions *centered*. The shift that makes
the most predictions *accurate* is different, and (measured on 11-28) it is LATER than
the median, for two reasons:
  1. AC Transit's errors are skewed (a long late tail), so the band catches the most
     predictions somewhat later than the median.
  2. The band's width depends on the prediction's own T = P - M. Predicting later makes
     T bigger and the band wider. At 0-2 min ahead this is most of the gain: with T held
     fixed, the best shift scores no better than the median. It's a property of the
     metric, not better prediction, so bench.run also reports acc_trueT_% (the band
     sized by the real time to arrival), which this effect can't move.
This finds the shift by trying candidates.

  python -m model.shift 2026-11-28      # median vs best shift per horizon bucket
"""

import argparse

import numpy as np

from bench.dataset import load_days
from bench.models import horizon_bucket
from scoring import caltrans

CANDIDATES_MIN = np.round(np.arange(-3, 3.001, 0.05), 2)   # -3 to +3 min in 3 s steps


def accurate_share(error_min, t_min, shift_min):
    """Share of predictions that would be accurate if each were moved `shift_min` later.

    Moving a prediction s minutes later shrinks its error by s (A - (P + s)) and
    makes it look s minutes further ahead (T = (P + s) - M), so the band widens a bit too.
    """
    return caltrans.is_accurate(error_min - shift_min, t_min + shift_min).mean()


def best_shift(error_min, t_min, candidates=CANDIDATES_MIN):
    """The candidate shift (minutes) with the highest accurate_share; ties go to the smallest move."""
    e = np.asarray(error_min, dtype=float)
    t = np.asarray(t_min, dtype=float)
    c = np.asarray(candidates, dtype=float)
    scores = np.array([accurate_share(e, t, s) for s in c])
    tied = c[scores == scores.max()]
    return float(tied[np.argmin(np.abs(tied))])


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("days", nargs="+")
    args = p.parse_args()
    df = load_days(args.days)
    df = df.assign(bucket=horizon_bucket(df),
                   err=(df.arrival_time - df.act_predicted) / 60,
                   t=(df.act_predicted - df.made_at) / 60)
    print("%-8s %9s | %7s %8s | %7s %8s | %7s" % ("bucket", "rows", "median", "acc", "best", "acc", "no shift"))
    for b, g in df.groupby("bucket"):
        med = float(g.err.median())
        best = best_shift(g.err, g.t)
        print("%-8s %9d | %+7.2f %7.1f%% | %+7.2f %7.1f%% | %6.1f%%" % (
            b, len(g), med, 100 * accurate_share(g.err, g.t, med),
            best, 100 * accurate_share(g.err, g.t, best), 100 * accurate_share(g.err, g.t, 0)))


if __name__ == "__main__":
    main()
