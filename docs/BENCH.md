# Phase 4 test bench

How to build and score your own predictor against AC Transit and the timetable.

## 1. Build example tables (once per day of data)

```
python -m bench.dataset --from-s3 2026-12-01..2026-12-14
```

This writes `data/bench/<day>.parquet`. Each row is one AC Transit prediction that
the scoreboard scores, meaning it was made in the 30 min before a known actual arrival:

| column | meaning |
|---|---|
| trip_id, start_date, stop_sequence | which bus trip and which stop on it |
| route_id, stop_id, vehicle_id | context |
| made_at | when AC Transit made the prediction (unix seconds) |
| act_predicted | AC Transit's predicted arrival |
| scheduled_time | the timetable's arrival |
| arrival_time | **the answer** (inferred from GPS, docs/ground-truth.md) |

## 2. Write a model

It's a class with two methods (see `bench/models.py` for examples):

```python
class MyModel:
    def fit(self, train):        # train: rows from earlier days, WITH arrival_time
        ...
        return self

    def predict(self, X):        # X: test rows WITHOUT arrival_time
        return predicted_unix_times   # one per row, same order
```

## 3. Score it

```
python -m bench.run --train 2026-12-01..2026-12-10 --test 2026-12-11..2026-12-14 --model mymodel:MyModel
```

This prints accuracy (Caltrans band), early %, late %, mean and mean absolute error, accuracy with
the band sized by the real time to arrival, and accuracy at 1/5/10/20/30 min before arrival. It covers AC Transit, the timetable and your model,
all on **exactly the same minutes**.

## Rules the bench enforces

1. **Test days come after training days.** Otherwise you'd be training on the future.
2. **`predict` never sees `arrival_time`.** It's removed before the call.
3. **No lookahead.** A row's prediction may use only that row and what `fit` learned.
   For example, using a *later* AC Transit prediction for the same stop is cheating.
   The bench catches this: it re-predicts with all rows after a cutoff removed and fails
   your model if any earlier prediction changes.

One rule it can't check: any new feature you add (vehicle positions, traffic, ...)
must be knowable at `made_at`.

## Where to start

- `RouteHorizonBias` is the worked example: AC Transit's prediction plus the median
  error for that route and horizon. It's a baseline, not the project's model.
- Shifting by the median error isn't what maximizes the Caltrans score: errors are
  skewed, and a later prediction gets a wider band (its own T grows). The second effect
  is a property of the metric, not better prediction, so also watch `abs_err_min` and
  `acc_trueT_%` (the band sized by the real time to arrival), which it can't move.
- Hold out whole days, and report results on days the model never saw.
