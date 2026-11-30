# Model log

One entry per idea. All results are on held-out days, with every predictor scored on the same minutes.

Columns:
- **Caltrans**: the official score.
- **true-T**: the same band, sized by the real time to arrival.
- **MAE**: mean absolute error, in minutes.

## 2026-11-29: train 11-27 (partial) + 11-28 → test 11-29 (4,566,585 minutes)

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

- Weekday days (Dec 1+): retrain, and check the gain holds outside the holiday.
- Features from the vehicle feed known at made_at (distance to the stop, recent speed): the likely way to beat AC Transit in the last minutes.
- Per-route results: where does the model help or hurt?
