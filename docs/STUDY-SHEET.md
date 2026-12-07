# Study sheet: defend this project in an interview

Read this until you can answer every question out loud without looking.

## The one-paragraph pitch

I logged AC Transit's live arrival predictions every 30 s and bus GPS positions to S3
from an EC2 server. From the GPS track I inferred when each bus actually reached each
stop (the ground truth). Then I scored AC Transit's predictions with Caltrans'
published accuracy band. Finally I trained a model that corrects AC Transit's
prediction, and tested it on a day it never saw. A nightly Kubernetes job on the same
server scores each day into Postgres, with CloudWatch alarms emailing me if logging or
scoring stops.

## The pipeline, in order

1. **Logger** (`logger/`): polls the feeds, writes raw protobuf snapshots, and uploads them to S3 every 10 min.
2. **Ground truth** (`groundtruth/`, `docs/ground-truth.md`): turns GPS points into "bus X reached stop S at time A".
3. **Scoring** (`scoring/caltrans.py`): each prediction has T = P − M (how far ahead) and error = A − P. It is accurate if −ln(T+1.3) < error < ln(T+1.5). Each trip-stop is judged in one-minute bins over the 30 min before arrival, and each bin uses its latest prediction.
4. **Nightly job** (`pipeline/daily.py`, `deploy/k8s/`): a k3s CronJob downloads yesterday's data, scores it, loads Postgres, and sends a heartbeat metric.
5. **Bench** (`bench/`): examples = exactly the predictions the scoreboard scores. Models fit on earlier days and predict later days. The bench hides the label, checks for lookahead, and scores every predictor on the same minutes.
6. **Models** (`model/`): AC Transit's prediction plus a learned correction.

## The models

| model | what it does |
|---|---|
| RouteHorizonBias (baseline) | adds the median past error for that route and "minutes ahead" bucket |
| BandShift | adds the shift that made the most past predictions *accurate* in that bucket (searched −3..+3 min in 3 s steps) |
| Boosted | LightGBM predicts AC Transit's error from minutes ahead, AC's predicted lateness vs the timetable, stop number in the trip, time of day, and route. It uses L1 loss, so it predicts the median error |
| BoostedGated | Boosted, but in each horizon bucket it keeps AC Transit's own prediction if AC Transit was more accurate there on held-out training trips (AC Transit is very good in the last minutes) |
| BoostedBandShift | Boosted plus a per-bucket band shift. It exists to show the shift games the metric |

Results: see the README's Results section and `docs/MODEL-LOG.md`.

## The finding worth leading with in a research interview

The best shift is **later** than the median, and most of that gain close to the stop
comes from the metric, not from better prediction. The band's width uses the
prediction's own T = P − M. If you predict later, T gets bigger and the band gets wider.
With T held fixed, the best shift at 0–2 min scores no better than the median (91.0% vs
91.5% on 11-28). So I report two honest numbers next to the Caltrans score: mean
absolute error, and accuracy with the band sized by the real time to arrival (A − M).
A model that only games the band improves the first number but not those two.

## Questions you should be able to answer

1. Why infer arrivals from GPS instead of using the feed's "stopped at" or the stop disappearing from predictions?
2. Why are all predictors scored on exactly the same minutes?
3. Why does each minute bin use the latest prediction, not the average?
4. Why split train/test by whole days, with test after train?
5. Why can't a feature use an *earlier* AC Transit prediction for the same stop, even though it's in the past? (The bench only keeps rows made ≤30 min before the real arrival. "This is the first row I've seen" would leak when the bus actually came.)
6. What does the lookahead check do, and what can't it catch?
7. Why L1 loss (median) rather than L2 (mean)? (Errors have a long late tail. The mean gets dragged by rare very late buses.)
8. Why are the gate and the band shift learned on held-out trips, not the trees' own training rows? (The trees fit their own rows too well, so the leftover errors there look smaller than they will on new data.)
9. Why hold out whole trips, not random rows? (Rows of one trip are near-duplicates 30 s apart. Random rows would put copies on both sides.)
10. Why does the tree model lose to AC Transit in the last couple of minutes but win far out? (Close in, AC Transit likely knows where the bus is right now, which my per-row features don't. Far out, its systematic lateness is learnable from route, time of day and schedule. That's why the gated model hands the close range back to AC Transit. Update: once weekdays were in the training data, plain Boosted beat AC Transit at 1 min too (98.4% vs 97.8% on Dec 3), so the gate now costs a little.)
11. What's the main weakness? ("Too early" misses, the ones that make a rider miss the bus, more than double on weekdays: about 1% → 2.2–2.5%. And limited data: two adjacent weekdays from one week, one training set.)
15. Did it hold on weekdays? (Yes. Trained on UTC Nov 27 – Dec 2 and tested separately on two full weekdays, UTC Dec 3 and Dec 4. True-lead accuracy went 76.6% → 85.8% and 75.9% → 85.6%; average error 1.90 → 1.45 and 1.90 → 1.44 min, 24% less. AC Transit is weaker on weekdays: it runs about 1.6 min late.)
16. How much is the ML actually adding over something simple? (Honestly, most of the gain is correcting AC Transit's lateness. A per-route median shift gets 84.0–84.3% true-lead on Dec 3–4. The trees add about 1.5 points, 0.08 min less error, and about 5 points at 30 min out.)
17. Plain Boosted beat BoostedGated slightly on Nov 30 and Dec 3–4. Why keep reporting the gated one? (I chose it before seeing those days. Picking the winner after looking at the test days is tuning on the test set and makes the number optimistic. I can switch for the *next* test, chosen in advance from these results.)
12. Why k3s on one EC2 instance and not EKS? (Cost: EKS's control plane alone is about $73 a month. One small instance covers a daily batch job.)
13. How do you know the nightly job ran? (It puts a DaysLoaded metric. A CloudWatch alarm treats a missing value as breaching and emails me via SNS.)
14. Why is the image tag the git commit, and why immutable? (You always know what code ran, and you can roll back.)

## Honest limits (say these before they're asked)

- Little data: the weekday result is two adjacent days (UTC Dec 3 and Dec 4) from one week, with one training set (UTC Nov 27 – Dec 2, which includes the Thanksgiving weekend). Earlier tests: UTC Nov 29 and Nov 30, trained on the holiday weekend only.
- Days are UTC days, 4 pm to 4 pm Pacific. So the earlier "weekday" test (Nov 30) includes Sunday evening and misses Monday's evening rush. Dec 3 and Dec 4 are full weekdays.
- The ground truth is inferred from GPS. It hasn't been checked against a person standing at the stop yet (the ride-along is planned).
- One-minute bins instead of Caltrans' overlapping two-minute windows (documented in DECISIONS.md).
- No week-to-week variation yet; a later full week is the next test. AC Transit itself varies by day (71.3–74.7% Caltrans on UTC Dec 1–4).
