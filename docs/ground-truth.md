# Ground truth: when did the bus actually arrive?

Every accuracy number in this project depends on this. A prediction's error is
`actual − predicted`, so if "actual" is wrong, every score is wrong.

## 1. What "arrived" means

**A bus has arrived at a stop when it gets within `r` meters of the stop,
measured along its own route.**

- This matches what a rider means by "the bus is here": the bus pulling up,
  not its doors opening, which GPS can't see anyway.
- **Measured along the route, not as a circle.**
  - Each GPS ping is snapped onto the trip's own shape, giving "the bus is X
    meters into the trip."
  - Each stop's position along the same shape is already in the schedule
    (`stop_times.shape_dist_traveled`, in meters).
  - The bus arrives when its distance along the route reaches
    `stop_distance − r`.
  - A circle around the stop would fire for a bus on a parallel street or
    approaching from a cross street. Distance along the route only counts
    progress toward this stop.
- **Pings rarely land at the stop.** They're 30 s apart, and the bus covers
  135–400 m between them. So the crossing time is estimated from the last ping
  before the point and the first ping after it.
- **The radius `r` is small, about 20–30 m (roughly the GPS error).**
  - A larger `r` moves every arrival earlier by about `r ÷ speed`, so 100 m at
    5 m/s is about 20 s early on every arrival. That's a systematic bias.
  - The Caltrans accuracy band is lopsided (it allows more lateness than
    earliness), so a bias like that changes scores.
  - Going much smaller than the GPS error just measures noise.
  - The chosen value goes in DECISIONS.md and is the same for every model
    being scored.

## 2. Why not use the feed's own signals?

The feed's own signals (a stop dropping out of the trip updates, or a vehicle
reporting `STOPPED_AT`) are **conclusions drawn by the same system whose
predictions we are scoring**. Using them as the truth means grading that
system against itself.

- **Example:** a bus is actually 2 minutes late, but the feed drops the stop
  at the predicted time, because its software believes the bus has passed.
  "Actual" then equals "predicted," and the error is recorded as 0.
  - Late buses would look on time.
  - AC Transit's predictions would score better than they really are.
  - The only way to "beat" them would be to copy them.
- **GPS positions are different:** they're raw measurements from a device on
  the bus, independent of the prediction algorithm.
  - Their errors (about 10 m of noise, plus some delay) have nothing to do
    with whether a prediction was right.
  - They can be checked independently, by riding along and recording real
    arrival times.
  - "Stop disappeared" is an output of the predictor itself, so its mistakes
    line up with the prediction's mistakes.

## 3. Method

Code: `groundtruth/shapes.py` (snapping) and `groundtruth/arrivals.py`
(inference). Each vehicle on each trip is handled separately.

1. **Snap** each ping to the trip's shape, giving meters along the route.
   - Time comes from `position_timestamp`, not from when we received the ping.
   - Search only between `R − 30 m` and `R + 30 m/s × elapsed + 25 m`, where
     `R` is where the bus was on the previous ping. Routes that use the same
     street twice would otherwise snap to the wrong pass.
2. **Drop off-route pings:** anything more than 50 m from the shape. These are
   buses driving to the first stop, detouring, or carrying the wrong trip
   label.
3. **No going backwards.** A bus doesn't reverse along its route, so small
   backward steps are GPS jitter and the position is held where it was.
4. **Find the crossing.** For each stop, take the last ping before
   `stop_distance − 25 m` and the first ping at or after it, and interpolate
   the time assuming steady speed between them.
   - A bus waiting at a red light before the stop is handled naturally: the
     "before" ping is the last one at the light, not the first.
5. **Refuse to guess** (no arrival time recorded) when:
   - the two pings are more than 90 s apart
   - the bus was already past the stop at the first ping we have
   - the bus never reached the stop in our data

**First run** (overnight 2026-11-27 sample, 189 vehicle-trips):

- 98% of stops that pings bracketed got an arrival time. The rest were gaps
  over 90 s.
- Arrival times always increased along each trip.
- Compared with the schedule: median **82 s late**, 5th–95th percentile
  −2 to +13 min. That's plausible for real buses.
- A few arrivals were 1–9 hours off schedule. The cause is AC Transit's
  feed, not our code: 5 buses were still labeled with a trip scheduled hours
  earlier (e.g. a 3:16 pm trip seen at 12:17 am). `groundtruth/schedule.py`
  flags any vehicle-trip whose median arrival is more than 60 min off
  schedule as `stale_trip_label`, and it isn't scored. After that filter,
  the median is 77 s late and the 95th percentile is 10 min late.

## 4. Validation

### Check A: against Caltrans' published AC Transit numbers (done 2026-11-28)

Caltrans publishes stop-level metrics for AC Transit's 511 feed ("Bay Area 511
AC Trip Updates", Jan 2026 weekdays: 9,566 stop-directions, about 1.04
billion predictions) at
`analysis.dds.dot.ca.gov/rt_stop_metrics/name-bay-area-511-ac-trip-updates/`.

The numbers below are averages weighted by prediction count. The stop data
sits inside the page's map layer; the charts on the page itself failed to
render.

| Metric | Caltrans (Jan 2026 weekdays) | Ours (2026-11-27 overnight) |
|---|---|---|
| Mean prediction error | 1.44 min, bus later than predicted | **1.33 min**, bus later than predicted |
| "Bus catch likelihood" (bus arrives at or after the predicted time) | 77.2% | **73.7%** |
| Per-route mean error, routes 72M / 57 / 800 / 1T / 18 / 72 / 76 | 1.57 / 1.39 / 1.45 / 1.17 / 1.46 / 1.56 / 1.65 | 1.21 / 0.81 / 1.87 / 0.53 / 0.84 / 1.87 / 1.23 |
| Minutes with at least 2 predictions | 99.5% | 84% (not comparable; see below) |

**What this means:** our ground truth agrees with Caltrans' on the direction
and size of AC Transit's errors. Buses arrive about 1.3–1.4 min after the
prediction, and a rider following the prediction exactly catches the bus
about three times in four.

If our arrival times were systematically early or late, the mean error would
be off by about that much. It isn't. This is **agreement, not proof**:

- The periods differ: January weekdays vs. Thanksgiving overnight.
- The feeds differ: their 511 feed vs. our AC Transit API feed. Both come
  from the same vehicle system.
- Caltrans doesn't say how it determines actual arrivals.
- Per-route numbers differ by up to about 0.6 min, which is expected on a few
  hours of holiday-night data.
- Completeness isn't comparable. Caltrans counts predictions in 2-minute
  windows; ours uses 1-minute bins and counts a prediction only when AC
  Transit updates it (about every 30 s).

Caltrans' sign convention: its report says "predicted − actual" and labels
our sign "early". Its labels ("1-3 min early" for most stops) and its
catch-likelihood figure only line up with ours under that reading.

**First full day** (2026-11-28 UTC, Fri 4 pm to Sat 4 pm Pacific, the day
after Thanksgiving):

- 164,822 trip-stops, 4.79 million scored minutes.
- AC Transit: **82.6%** accurate, mean error **+0.64 min**.
- Timetable: **60.5%** accurate.

Per-route mean errors are 0.0–1.2 min (51B 0.03, 1T 0.50, 18 0.68, 72M 1.20).
That's smaller than Caltrans' January weekday average of 1.44 min, which fits a
light holiday-traffic day better than a bug. Accuracy by minutes before
arrival:

| Predictor | 1 min | 5 min | 10 min | 20 min | 30 min |
|---|---|---|---|---|---|
| AC Transit | 97.9% | 88.0% | 83.3% | 79.2% | 78.4% |
| Timetable | 21.1% | 47.4% | 59.3% | 68.6% | 72.9% |

**To redo on a normal weekday:** run the scoreboard on a weekday after
Thanksgiving week (2026-12-01 to 12-04) and compare per route with Caltrans.

### Check B: ride-along (to do)

Ride a few trips and record real arrival times at stops: the moment the bus
is about one bus-length from the stop, to match R = 25 m. Then compare them
with `data/tables/arrivals/<day>.parquet`. Target: within ±10–15 s. This is
the only check that doesn't depend on AC Transit's own vehicle data.
