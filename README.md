# Bay Area transit arrival predictor

Goal: predict AC Transit (later BART) arrival times more accurately than the
official real-time predictions, scored with Caltrans' GTFS-RT
prediction-accuracy definition, and publish a live public scoreboard of both.

Status: **Phases 0–4 done.** The logger archives 24/7 on EC2 → S3. Every
night a k3s CronJob infers actual arrivals, scores AC Transit and the timetable
with the Caltrans metric, and loads Postgres. Email alarms cover a stopped logger
or a missed night. **Phase 4** (our own model) is built and scored on a held-out day.
Results are below; the bench is described in `docs/BENCH.md`.

## Results

Every predictor is scored on the same prediction-minutes, on a day the model never saw.
"True-lead accuracy" uses Caltrans' band but sizes it by the real time to arrival,
which can't be gamed (see below).

Days are **UTC days**, as the data is stored: each one runs 4 pm to 4 pm Pacific.
So the training days below start on Thanksgiving afternoon (Thu Nov 26) and end
Sunday Nov 29 at 4 pm Pacific.

**Mostly weekday: trained on UTC Nov 27–29, 2026, tested on UTC Nov 30 = Sun 4 pm → Mon 4 pm Pacific**
(5.38M prediction-minutes; includes Sunday evening, not Monday's evening rush)

| predictor | Caltrans accuracy | true-lead accuracy | mean abs. error | late | early | @1 min | @30 min |
|---|---|---|---|---|---|---|---|
| timetable | 57.5% | 58.7% | 2.85 min | 37.8% | 4.8% | 19.8% | 69.8% |
| AC Transit (official) | 78.5% | 80.7% | 1.68 min | 19.6% | 1.9% | 97.8% | 71.6% |
| **ours: BoostedGated** | **83.8%** | **85.0%** | **1.45 min** | **13.6%** | 2.6% | **97.8%** | **79.9%** |

**Holiday weekend: trained on UTC Nov 27–28, tested on UTC Nov 29 = Sat 4 pm → Sun 4 pm Pacific** (4.57M prediction-minutes)

| predictor | Caltrans accuracy | true-lead accuracy | mean abs. error | @1 min | @30 min |
|---|---|---|---|---|---|
| timetable | 59.2% | 60.4% | 2.85 min | 20.2% | 71.8% |
| AC Transit (official) | 83.0% | 84.0% | 1.52 min | 97.9% | 78.8% |
| **ours: BoostedGated** | **85.4%** | **85.5%** | **1.42 min** | **97.9%** | **86.4%** |

- **Model** (`model/models.py`): LightGBM learns AC Transit's error from single-row
  features (minutes ahead, AC's predicted lateness vs the timetable, stop number, time of
  day, route). In each horizon bucket it hands the prediction back to AC Transit if AC
  Transit did better on held-out training trips. That happens in the last minutes, where
  AC Transit likely knows exactly where the bus is.
- **The metric can be gamed.** Caltrans sizes the band by the prediction's own lead time,
  so predicting later widens the band. Shifting predictions for the Caltrans score alone
  matches our model on that score (85.1%) while getting worse than AC Transit by honest
  measures (82.7% with the true lead time). So we report the true-lead accuracy and the
  absolute error next to the Caltrans number (`model/shift.py`, `docs/MODEL-LOG.md`).
- **Most of the gain is a lateness correction.** AC Transit's predictions run late (+1.1
  min on the Nov 30 test day). A per-route, per-horizon median shift (`RouteHorizonBias`) already
  gets to 84.3% true-lead accuracy; the trees add about 0.7 points and 0.06 min of error on
  top, mostly far from the stop. Full table: `docs/MODEL-LOG.md`.
- **The cost:** "too early" (the rider can miss the bus) rises a little: 1.9% → 2.6%.
- **Caveats:** one mostly-weekday test day so far (Sunday evening + Monday to 4 pm), after
  training only on the holiday weekend. Ground truth
  is inferred from GPS, not yet checked by hand.

## What's archived

| Feed | Source | Every |
|---|---|---|
| `act_tripupdates`, `act_vehicles` | AC Transit's own API (primary) | 30 s |
| `511_ac_tripupdates`, `511_ac_vehiclepositions` | 511.org (backup, 60 req/h cap) | 150 s |
| `bart_tripupdates` | BART | 30 s |
| `static/act`, `static/511_ac`, `static/bart` | Static GTFS schedules, saved when changed | daily check |

Each realtime feed joins only to its own source's static schedule (AC
Transit's API and 511 use different stop IDs).

## Layout

- `logger/logger.py`: polls the realtime feeds, writes gzip snapshots (stdlib only)
- `logger/fetch_static.py`: archives static GTFS when it changes (stdlib only)
- `deploy/`: EC2 provisioning, systemd units, S3 uploader, key loading. See `docs/DEPLOY.md`
- `tools/`: laptop-side analysis helpers (below)
- `groundtruth/`, `scoring/`, `pipeline/`: actual arrivals, Caltrans scoring, the nightly job
- `bench/`: Phase 4 test bench (build examples, fit/score models). See `docs/BENCH.md`
- `model/`: our predictors (band-shift analysis, LightGBM models). Results in `docs/MODEL-LOG.md`, interview prep in `docs/STUDY-SHEET.md`
- `deploy/k8s/`: k3s manifests. See `docs/K8S-PLAN.md`
- `tests/`: unit tests (`.venv\Scripts\python -m pytest -q tests`)
- `DECISIONS.md`: every design decision and why

## Working with the data (laptop)

```
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt

# 1. Pull a day (UTC date) from S3
powershell -ExecutionPolicy Bypass -File .\tools\sync.ps1 -Day 2026-11-27
powershell -ExecutionPolicy Bypass -File .\tools\sync.ps1 -Day 2026-11-27 -Feeds static

# 2. Look at it
.venv\Scripts\python tools/inspect_feed.py trips data/raw/act_tripupdates
.venv\Scripts\python tools/inspect_feed.py trip <trip_id> data/raw/act_tripupdates --stop <stop_id>

# 3. Flatten to Parquet for pandas
.venv\Scripts\python tools/extract.py data/raw/act_vehicles/2026-11-27 data/raw/act_tripupdates/2026-11-27

# 4. Check the archive has no gaps
.venv\Scripts\python tools/coverage.py 2026-11-27

# 5. Infer actual arrivals and score AC Transit's predictions (Caltrans metric)
.venv\Scripts\python tools/scoreboard.py 2026-11-27
```

- `groundtruth/`: actual arrival times from vehicle positions (see `docs/ground-truth.md`)
- `scoring/`: the Caltrans accuracy band, minute bins, and the timetable baseline
- `pipeline/daily.py`: the daily job; scores a day and loads it into Postgres (`db/schema.sql`).
  `python -m pipeline.daily 2026-11-27` with `DATABASE_URL` set in `.env`

## Docker (local)

Images: `docker/logger.Dockerfile` (stdlib logger) and `docker/pipeline.Dockerfile`
(daily job). `compose.yaml` runs Postgres plus the pipeline:

```
docker compose up -d --wait db
docker compose run --rm pipeline 2026-11-27      # scores ./data, loads Postgres
docker compose exec db psql -U transit -c "SELECT * FROM scoreboard"
```

Database tests: start any throwaway Postgres and set `TEST_DATABASE_URL`
(see `tests/test_db.py`).

Server health: `powershell -ExecutionPolicy Bypass -File .\deploy\status.ps1 -Bucket logan-transit-raw-2026`

## Cluster (server)

```
bash deploy/push-image.sh                    # build arm64 image, push to ECR (tag = commit)
.\deploy\k8s-deploy.ps1                      # apply deploy/k8s/*.yaml with that image
.\deploy\backfill.ps1 2026-12-01..2026-12-04 # score past days on the cluster
.\deploy\alarms.ps1 -Email you@example.com   # (re)create the email alarms
.\deploy\ssm-run.ps1 -Command "k3s kubectl -n transit get pods,jobs"
```
