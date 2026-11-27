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

_(After 1 and 2.)_

## 4. Validation

_(The ride-along plan: how ground truth gets checked against times recorded in person.)_
