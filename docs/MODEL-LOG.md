# Model log

One entry per idea. All results are on held-out days, with every predictor scored on the same minutes.

Days are UTC days (how the data is stored), so each runs 4 pm → 4 pm Pacific:
11-27 starts Thanksgiving afternoon (Thu 11-26, partial), 11-28 = Fri→Sat, 11-29 = Sat→Sun,
11-30 = Sun→Mon, 12-01 = Mon→Tue, 12-02 = Tue→Wed, 12-03 = Wed→Thu, 12-04 = Thu→Fri.

Columns:
- **Caltrans**: the official score.
- **true-T**: the same band, sized by the real time to arrival.
- **MAE**: mean absolute error, in minutes.

## 2026-12-09: PLAN for the full-week test (written before the test data was scored)

- **Train:** UTC 11-27..12-06. **Test:** UTC 12-07..12-13 (Sun 12-06 4 pm → Sun 12-13 4 pm Pacific, one full week),
  each day reported separately, plus the whole week pooled.
- **Headline: `Boosted`** (no gate). Chosen from the 12-03/12-04 results, where it matched BoostedGated on true-T and
  beat it on Caltrans (85.2 vs 84.6) and at 1 min (98.4 vs 97.8). Headline numbers: true-T and MAE vs AC Transit,
  per day (the range across the 7 days) and pooled.
- **Also reported, not headline:** timetable, AC Transit, RouteHorizonBias, BandShift, BoostedGated.
- Any new model (e.g. a below-median correction for early misses) is reported as exploratory on this week unless
  it is committed before the 12-13 data is scored (00:40 UTC 12-14).

## 2026-12-08: where BoostedGated helps and hurts (same split as below; `python -m model.breakdown --train 2026-11-27..2026-12-02 --test 2026-12-03 2026-12-04`)

By route (12-03 / 12-04):
- True-T improves on every route with ≥20k minutes (55 / 56 routes): at least +2.7 / +3.1 points, median +9.0 / +9.1.
- The model is worse than AC Transit on 10 / 13 small routes, 0.2% / 0.5% of minutes.
- The largest gains (+14 to +20) are where AC Transit is worst: routes 70, 72, 72L, 28, 210, 34, 76 (route 70: 63–68% → 83–84%).

By minute before the real arrival (12-03; 12-04 within about 1 point):

| min | early AC → model | late AC → model | true-T AC → model |
|---|---|---|---|
| 1 | 0.4 → 0.4 | 1.9 → 1.9 | 97.5 → 97.5 |
| 2 | 0.7 → 1.7 | 8.1 → 8.1 | 96.5 → 95.1 |
| 3 | 0.9 → 2.2 | 10.2 → 10.2 | 94.3 → 91.2 |
| 5 | 1.1 → 3.0 | 13.5 → 6.4 | 90.4 → 91.3 |
| 10 | 1.2 → 3.7 | 21.9 → 9.7 | 80.9 → 87.6 |
| 15 | 1.1 → 3.6 | 28.1 → 12.7 | 73.6 → 84.7 |
| 20 | 1.0 → 3.0 | 32.0 → 15.3 | 69.1 → 82.6 |
| 30 | 0.8 → 0.1 | 35.5 → 23.0 | 65.1 → 78.1 |

Takeaways:
- **The extra "too early" misses peak 10–15 min out**, not near the stop: only ~14% are made ≤5 min before arrival.
  About two-thirds were not early under AC Transit (the correction created them); the median one is 3.5 min early.
- **The model loses 2–3 min out** (true-T −1.4 and −3.1). The gate and the correction use the *predicted* lead
  (P − M), but these bins are by the *real* one (A − M). A bus AC Transit put ~6 min away that arrived in 2 still gets
  the lateness correction, pushing it further from the truth. Hence late is unchanged there and only early grows.
- Idea (not tried): aim the correction below the median (e.g. a 40th-percentile quantile loss) in the 5–20 min range
  to trade a little lateness for fewer early misses. Choose it before the full-week test, not on it.

## 2026-12-07: full weekdays. Train 11-27..12-02 → test 12-03 (Wed 4 pm → Thu 4 pm) and 12-04 (Thu 4 pm → Fri 4 pm), each separately

Design fixed before running: one training set (6 days, 57.9M rows, incl. the holiday weekend and 3 weekday-ish days), two
fully weekday test days scored separately, BoostedGated as the headline. 12-03: 5,737,231 minutes; 12-04: 5,580,905.

| predictor | test day | Caltrans | true-T | MAE | early | late | @1 | @5 | @10 | @20 | @30 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| timetable | 12-03 | 51.7 | 53.0 | 3.87 | 3.9 | 44.4 | 17.2 | 39.5 | 50.0 | 59.2 | 63.6 |
| | 12-04 | 51.4 | 52.7 | 3.53 | 4.1 | 44.5 | 16.8 | 38.8 | 49.5 | 59.1 | 63.7 |
| AC Transit | 12-03 | 73.7 | 76.6 | 1.90 | 1.0 | 25.3 | 97.8 | 85.4 | 76.9 | 67.0 | 63.8 |
| | 12-04 | 72.9 | 75.9 | 1.90 | 0.9 | 26.2 | 97.7 | 84.8 | 76.0 | 66.0 | 63.2 |
| RouteHorizonBias (median shift) | 12-03 | 83.5 | 84.3 | 1.53 | 2.4 | 14.1 | 98.9 | 90.8 | 86.4 | 81.7 | 72.2 |
| | 12-04 | 83.1 | 84.0 | 1.53 | 2.3 | 14.7 | 98.8 | 90.7 | 85.9 | 81.3 | 71.8 |
| BandShift (Caltrans-optimal shift) | 12-03 | 84.9 | 83.5 | 1.52 | 3.1 | 11.9 | 96.9 | 91.7 | 86.7 | 83.0 | 74.9 |
| | 12-04 | 84.6 | 83.2 | 1.52 | 3.0 | 12.4 | 96.9 | 91.6 | 86.4 | 82.5 | 74.6 |
| Boosted | 12-03 | 85.2 | 85.8 | 1.44 | 2.4 | 12.4 | 98.4 | 90.7 | 86.7 | 81.9 | 76.9 |
| | 12-04 | 85.0 | 85.7 | 1.43 | 2.3 | 12.8 | 98.3 | 90.6 | 86.4 | 81.7 | 76.8 |
| **BoostedGated** (headline, chosen in advance) | 12-03 | 84.6 | 85.8 | 1.45 | 2.5 | 12.9 | 97.7 | 90.6 | 86.6 | 81.8 | 76.9 |
| | 12-04 | 84.4 | 85.6 | 1.44 | 2.2 | 13.4 | 97.7 | 90.5 | 86.3 | 81.6 | 76.7 |

Takeaways:
- **The gain holds on full weekdays and is larger.** AC Transit is weaker on weekdays (73–74% Caltrans, 25–26% late).
  BoostedGated: true-T 76.6 → 85.8 and 75.9 → 85.6; MAE 1.90 → 1.45 and 1.90 → 1.44 (−24%). The two days agree closely.
- **The trees add more over the median shift now:** +1.5 true-T, −0.08 min MAE, +4.7 at 30 min (vs +0.7 true-T on 11-30).
- **The gate now costs a little.** With weekday training data, plain Boosted beats AC Transit even at 1 min (98.4 vs 97.8),
  so handing the last minutes back to AC Transit loses Caltrans points (84.6 vs 85.2; true-T equal). BoostedGated stays the
  headline for this test because it was chosen first. Choosing the headline for the next test from these days is fair.
- **Gaming again:** BandShift has a higher Caltrans score than BoostedGated (84.9 vs 84.6) but lower true-T (83.5 vs 85.8)
  and higher MAE.
- **"Too early" misses more than double:** 1.0 → 2.5 and 0.9 → 2.2. Still the main weakness.
- Limits: two adjacent days, one training set, no week-to-week variation yet.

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

- Test on a full later week (e.g. UTC 12-07..12-11 + weekend) to see week-to-week variation. Pick that test's headline model in advance from the 12-03/12-04 results.
- Cut the extra "too early" misses (about 1% → 2.2–2.5% on the 12-03/12-04 weekdays).
- Features from the vehicle feed known at made_at (distance to the stop, recent speed): the likely way to beat AC Transit in the last minutes.
- Per-route results: where does the model help or hurt?
