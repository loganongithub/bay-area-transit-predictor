# Data exploration

Findings from the archived data, each with what it means for Phase 1.
Example route: **51B** (University – College – Rockridge).

## Static schedule (AC Transit API, `static/act`, downloaded 2026-11-27)

The schedule is valid from 2026-08-09 to 2027-04-03 and has 68 service IDs
(different patterns for weekdays, weekends and holidays).

### 1. Size

| | Count |
|---|---|
| Routes | 123 |
| Trips | 13,695 |
| Stops | 4,692 |
| Stop times | 639,131 |
| Shapes | 320 |

51B has 457 trips: 229 toward Rockridge BART (direction 0) and 228 toward
Berkeley Amtrak (direction 1). Those trips use 4 different shapes, so the
same route can follow slightly different paths depending on the trip.

**What it means:** the shape has to come from each trip's own `shape_id`, not
from the route.

### 2. Shapes: `shape_dist_traveled` is present, in meters

- Every row in `shapes.txt` and `stop_times.txt` has `shape_dist_traveled`.
- Summing the distances between consecutive shape points gives the same total
  as the file's own value: 7,914 m vs 7,914 m for `shp-51B-55`. So the unit is
  **meters**.
- Shape points are evenly spaced every **20 m**, so AC Transit resampled the
  shapes.
- Each stop's position along its trip comes directly from
  `stop_times.shape_dist_traveled`. For example, University Av & San Pablo Av
  is 814.36 m into trip 5741010.

**What it means:** you don't need to compute distances along the route for
stops. That leaves the vehicles: you still need to turn each GPS ping into a
distance along the same shape.

### 3. Scheduled times: real only at timepoints

- 85% of arrival times have nonzero seconds (e.g. `12:38:03`), but only
  **13.5% of stops are timepoints** (`timepoint=1`).
- On the sample 51B trip, timepoints land on whole minutes (12:37:00,
  12:43:00). The stops between them get times in proportion to distance.
  So the seconds come from **interpolation**, not from a real schedule.
- Arrival time equals departure time for 99.99% of rows, so the schedule
  doesn't model dwell time.
- **Times past midnight:** 14,597 rows (439 trips) have hours of 24 or more,
  up to `27:xx`.
  - A GTFS "service day" can run past midnight: `25:10:00` means 1:10 am on
    the next calendar day, for a trip that belongs to the previous day's
    service.
  - To turn these into real timestamps, add the time to the service date
    (`start_date`), not to the calendar date of the ping.

**What it means:** the schedule is a weak baseline at non-timepoints. Any code
that converts schedule times must handle hours of 24 or more. Late-night
trips that cross midnight are exactly where this goes wrong.

### 4. Stop spacing vs. polling rate

| | Median | 10th–90th percentile | Range |
|---|---|---|---|
| 51B stop spacing | 272 m | 164–455 m | 73–783 m |
| All AC Transit stop spacing | 297 m | 172–582 m | |

- A 51B trip is about 7.9 km and 31 stops, and takes about 31 min. That's an
  average scheduled speed of **4.5 m/s** (about 16 km/h), including stops.
- In 30 s between polls, a bus moving at that average covers about **135 m**,
  roughly half the gap between stops. At 13 m/s (cruising on a clear block),
  it covers about 400 m, which can skip a stop completely between two pings.

**What it means:** there's usually no ping *at* the stop. Arrival time has to
be estimated from the pings before and after it. The error depends on how far
apart those two pings are in time, and on whether the bus stopped in between.

## Realtime feeds (after a full day is pulled)

To answer from `data/tables/act_vehicles/<day>.parquet`:

- [ ] How often does a single vehicle's position actually change? Is it every
      30 s poll, or do some polls repeat the same position?
- [ ] How far behind is `position_timestamp` from `received_utc` (the age of
      the GPS fix when we got it)?
- [ ] What share of vehicle rows have a `trip_id`? What share of those trip
      IDs are in the static `trips.txt`?
- [ ] How far are pings from their shape (the GPS noise)?
