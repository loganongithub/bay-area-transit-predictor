"""Fit a model on earlier days and score it on later ones, next to AC Transit and the timetable.

  python -m bench.run --train 2026-11-28 --test 2026-11-29
  python -m bench.run --train 2026-12-01..2026-12-10 --test 2026-12-11..2026-12-14 \
      --model mymodel:MyModel

Every predictor is scored on exactly the same prediction rows, so on the same
minutes: the comparison is like for like. Test days must all come after the
training days (no training on the future).
"""

import argparse
import importlib
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from bench import models  # noqa: E402
from bench.dataset import BENCH_DIR, load_days  # noqa: E402
from pipeline.daily import expand_days  # noqa: E402
from scoring import caltrans  # noqa: E402

REPORT_HORIZONS = [1, 5, 10, 20, 30]


def load_model(spec):
    """'module:Class' (or 'Class' from bench.models) -> instance."""
    mod, _, cls = spec.rpartition(":")
    module = importlib.import_module(mod) if mod else models
    return getattr(module, cls)()


def check_split(train_days, test_days):
    overlap = set(train_days) & set(test_days)
    if overlap:
        raise ValueError("days in both train and test: %s" % sorted(overlap))
    if max(train_days) >= min(test_days):
        raise ValueError("test days must come after all training days (train ends %s, test starts %s)"
                         % (max(train_days), min(test_days)))


def features(examples):
    """What a model may see at predict time: everything except the label."""
    return examples.drop(columns=["arrival_time"])


def predict_checked(model, X, name):
    pred = np.asarray(model.predict(X), dtype=float)
    if pred.shape != (len(X),):
        raise ValueError("%s.predict returned shape %s for %d rows" % (name, pred.shape, len(X)))
    if not np.isfinite(pred).all():
        raise ValueError("%s.predict returned %d non-finite values" % (name, (~np.isfinite(pred)).sum()))
    return pred


def check_no_lookahead(model, X, pred, name, n_cutoffs=3, seed=0):
    """Predictions for rows made before a cutoff must not change when later rows are removed."""
    rng = np.random.default_rng(seed)
    for cut in rng.choice(X.made_at.to_numpy(), size=min(n_cutoffs, len(X)), replace=False):
        early = (X.made_at <= cut).to_numpy()
        again = predict_checked(model, X[early], name)
        if not np.allclose(again, pred[early], rtol=0, atol=1e-6):
            raise ValueError("%s looks ahead: its predictions for rows before %s change when later rows "
                             "are removed (it is using future rows of the test set)" % (name, cut))


def score_bins(examples, predicted_time):
    """Caltrans minute bins for one predictor's predictions on these example rows."""
    preds = examples[caltrans.KEY + ["made_at"]].assign(predicted_time=predicted_time)
    arr = examples[caltrans.KEY + ["arrival_time"]].drop_duplicates(caltrans.KEY)
    return caltrans.minute_bins(caltrans.score_predictions(preds, arr))


def summary_row(bins, name):
    row = {"predictor": name, "minutes": len(bins),
           "accurate_%": round(100 * bins.accurate.mean(), 1),
           "early_%": round(100 * bins.early.mean(), 1),
           "late_%": round(100 * bins.late.mean(), 1),
           "mean_error_min": round(bins.error_min.mean(), 2),
           "abs_err_min": round(bins.error_min.abs().mean(), 2),
           # Same band, but sized by the REAL time to arrival (A - M) instead of the prediction's
           # own T (P - M): predicting later can't widen its own tolerance here.
           "acc_trueT_%": round(100 * caltrans.is_accurate(bins.error_min, bins.error_min + bins.t_min).mean(), 1)}
    for h in REPORT_HORIZONS:
        row["@%dmin" % h] = round(100 * bins.accurate[bins.minute_bin == h].mean(), 1)
    return row


def evaluate(model, name, train, test, check=True):
    """Fit on train, predict test, return per-predictor summary (with baselines)."""
    model.fit(train)
    X = features(test)
    rows = []
    for pname, m in (("AC Transit", models.ACTransit()), ("timetable", models.Timetable()), (name, model)):
        pred = predict_checked(m, X, pname)
        if check and m is model:
            check_no_lookahead(m, X, pred, pname)
        rows.append(summary_row(score_bins(test, pred), pname))
    return pd.DataFrame(rows)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--train", nargs="+", required=True, help="days or ranges A..B")
    p.add_argument("--test", nargs="+", required=True, help="days or ranges A..B (after the training days)")
    p.add_argument("--model", default="RouteHorizonBias", help="module:Class, or a class in bench.models")
    p.add_argument("--bench-dir", default=BENCH_DIR)
    args = p.parse_args()
    train_days, test_days = expand_days(args.train), expand_days(args.test)
    check_split(train_days, test_days)
    model = load_model(args.model)
    train, test = load_days(train_days, args.bench_dir), load_days(test_days, args.bench_dir)
    print("train %s (%d rows), test %s (%d rows)" % (",".join(train_days), len(train),
                                                       ",".join(test_days), len(test)))
    board = evaluate(model, args.model, train, test)
    with pd.option_context("display.width", 200, "display.max_columns", 20):
        print(board.to_string(index=False))


if __name__ == "__main__":
    main()
