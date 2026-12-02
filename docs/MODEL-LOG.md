# Model log

One entry per idea. All results are on held-out days, with every predictor scored on the same minutes.

Days are UTC days (how the data is stored), so each runs 4 pm → 4 pm Pacific:
11-27 starts Thanksgiving afternoon (Thu 11-26, partial), 11-28 = Fri→Sat, 11-29 = Sat→Sun,
11-30 = Sun→Mon, 12-01 = Mon→Tue.

Columns:
- **Caltrans**: the official score.
- **true-T**: the same band, sized by the real time to arrival.
- **MAE**: mean absolute error, in minutes.

## 2026-12-01: first (mostly) weekday. Train 11-27..11-29 (holiday) → test 11-30 = Sun 4 pm → Mon 4 pm Pacific (5,384,657 minutes)

| predictor | Caltrans | true-T | MAE | early | late | @1 | @5 | @10 | @20 | @30 |
|---|---|---|---|---|---|---|---|---|---|---|
| timetable | 57.5 | 58.7 | 2.85 | 4.8 | 37.8 | 19.8 | 44.7 | 55.9 | 65.3 | 69.8 |
| AC Transit | 78.5 | 80.7 | 1.68 | 1.9 | 19.6 | 97.8 | 87.2 | 80.6 | 73.3 | 71.6 |
| RouteHorizonBias (median shift) | 83.3 | 84.3 | 1.51 | 2.9 | 13.8 | 98.6 | 90.4 | 85.6 | 81.2 | 74.5 |
| BandShift (Caltrans-optimal shift) | 84.5 | 83.6 | 1.49 | 3.5 | 12.0 | 97.1 | 91.6 | 86.2 | 82.5 | 75.8 |
| Boosted | 84.3 | 85.1 | 1.44 | 2.6 | 13.2 | 97.8 | 89.6 | 85.0 | 80.5 | 79.8 |
| **BoostedGated** (chosen as headline before this test) | 83.8 | 85.0 | 1.45 | 2.6 | 13.6 | 97.8 | 89.3 | 84.7 | 80.4 | 79.9 |

Takeaways:
- **The gain holds on a mostly-weekday day, and it's bigger.** The test day is Sunday evening plus Monday until 4 pm, so it has no weekday evening rush. AC Transit is worse on it (78.5% vs 83.0%) and runs later (+1.12 min). The model trained only on holiday data still cuts the error by 14% (1.68 → 1.45 min).
- **A simple median shift gets most of the way.** RouteHorizonBias reaches 84.3% true-T. The trees add +0.7 true-T, a smaller error, and most of the 30-minute gain (79.9 vs 74.5).
- **The gate didn't matter here.** Plain Boosted is slightly better (85.1 vs 85.0). BoostedGated stays the headline because it was picked before this test. Switching after seeing the test result would be tuning on the test day.
- **The band shift again scores higher on Caltrans than on true-T** (84.5 vs 83.6), the same gaming pattern.

## 2026-11-29: train 11-27 (partial) + 11-28 → test 11-29 = Sat 4 pm → Sun 4 pm Pacific (4,566,585 minutes)

| predictor | Caltrans | true-T | MAE | early | late | @1 | @5 | @10 | @20 | @30 |
|---|---|---|---|---|---|---|---|---|---|---|
| timetable | 59.2 | 60.4 | 2.85 | 4.7 | 36.1 | 20.2 | 46.0 | 57.7 | 67.3 | 71.8 |
| AC Transit | 83.0 | 84.0 | 1.52 | 4.3 | 12.7 | 97.9 | 88.0 | 83.8 | 79.7 | 78.8 |
| RouteHorizonBias (median shift) | 85.1 | 84.7 | 1.47 | 6.6 | 8.3 | 98.3 | 88.6 | 84.5 | 84.4 | 80.8 |
| BandShift (Caltrans-optimal shift) | 85.1 | 82.7 | 1.51 | 7.9 | 7.0 | 95.9 | 88.4 | 83.6 | 84.6 | 81.3 |
| Boosted (LightGBM, L1) | 85.7 | 85.3 | 1.42 | 5.7 | 8.6 | 96.4 | 88.0 | 84.2 | 82.5 | 86.5 |
| **BoostedGated** | 85.4 | **85.5** | **1.42** | 5.5 | 9.0 | 97.9 | 87.8 | 84.2 | 82.4 | 86.4 |
| BoostedBandShift | 85.7 | 83.9 | 1.44 | 6.8 | 7.5 | 94.3 | 88.6 | 83.2 | 82.9 | 87.4 |

Takeaways:
- **Band shifts game the metric.** They raise the Caltrans score but lower true-T, falling below AC Transit, especially in the last minute. Not used in the headline.
- **The trees win far from the stop** (@30: 86.5 vs 78.8) **and lose close in** (@1: 96.4 vs 97.9). Gating by horizon on held-out training trips gives the close range back to AC Transit. That gives the best true-T without losing the 30-minute gain.
- Train 11-28 only → test 11-29 gave almost the same numbers (Boosted without the gate: Caltrans 85.5, true-T 85.1, MAE 1.44). A second training day helped only a little.

## 2026-11-29: analysis (`python -m model.shift 2026-11-28`, in-sample)

The best Caltrans shift is later than the median in every horizon bucket. At 0–2 min,
holding T fixed, it is no better than the median (91.0% vs 91.5%). So the gain comes
from the band widening as T grows, not from better prediction.

## Next ideas

- Train on weekdays too (UTC 12-01..12-04 are fully weekday), and test on a full week, not one day. Weekdays vary: on UTC 12-01 AC Transit scored 74.7% (buses ran later vs schedule, per GPS).
- Cut the extra "too early" misses (1.9% → 2.6% on the 11-30 test day).
- Features from the vehicle feed known at made_at (distance to the stop, recent speed): the likely way to beat AC Transit in the last minutes.
- Per-route results: where does the model help or hurt?
