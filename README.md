# Bay Area transit arrival predictor

Goal: predict AC Transit (later BART) arrival times more accurately than the
official real-time predictions, scored with Caltrans' GTFS-RT
prediction-accuracy definition. A live public scoreboard of both is planned (Phase 5).

Status: **Phases 0–4 done.** The logger archives 24/7 on EC2 → S3. Every
night a k3s CronJob infers actual arrivals, scores AC Transit and the timetable
with the Caltrans metric, and loads Postgres. Email alarms cover a stopped logger
or a missed night. **Phase 4** (our own model) is built and scored on held-out days, including two full weekdays.
Results are below; the bench is described in `docs/BENCH.md`.

## Results

Every predictor is scored on the same prediction-minutes, on a day the model never saw.
"True-lead accuracy" uses Caltrans' band but sizes it by the real time to arrival,
which can't be gamed (see below).

Days are **UTC days**, as the data is stored: each one runs 4 pm to 4 pm Pacific.
Training always starts on Thanksgiving afternoon (Thu Nov 26).

**Full weekdays: trained on UTC Nov 27 – Dec 2, 2026, tested separately on UTC Dec 3 (Wed 4 pm → Thu 4 pm Pacific)
and Dec 4 (Thu 4 pm → Fri 4 pm)** (5.74M and 5.58M prediction-minutes). The design and the headline model were fixed before the run.

| predictor | test day | Caltrans accuracy | true-lead accuracy | mean abs. error | late | early | @1 min | @30 min |
|---|---|---|---|---|---|---|---|---|
| timetable | Dec 3 | 51.7% | 53.0% | 3.87 min | 44.4% | 3.9% | 17.2% | 63.6% |
| | Dec 4 | 51.4% | 52.7% | 3.53 min | 44.5% | 4.1% | 16.8% | 63.7% |
| AC Transit (official) | Dec 3 | 73.7% | 76.6% | 1.90 min | 25.3% | 1.0% | 97.8% | 63.8% |
| | Dec 4 | 72.9% | 75.9% | 1.90 min | 26.2% | 0.9% | 97.7% | 63.2% |
| **ours: BoostedGated** | Dec 3 | **84.6%** | **85.8%** | **1.45 min** | **12.9%** | 2.5% | 97.7% | **76.9%** |
| | Dec 4 | **84.4%** | **85.6%** | **1.44 min** | **13.4%** | 2.2% | 97.7% | **76.7%** |

Earlier tests, trained only on the holiday weekend (UTC Nov 27–29):

**Mostly weekday: tested on UTC Nov 30 = Sun 4 pm → Mon 4 pm Pacific**
(5.38M prediction-minutes; includes Sunday evening, not Monday's evening rush)

| predictor | Caltrans accuracy | true-lead accuracy | mean abs. error | late | early | @1 min | @30 min |
|---|---|---|---|---|---|---|---|
| timetable | 57.5% | 58.7% | 2.85 min | 37.8% | 4.8% | 19.8% | 69.8% |
| AC Transit (official) | 78.5% | 80.7% | 1.68 min | 19.6% | 1.9% | 97.8% | 71.6% |
| **ours: BoostedGated** | **83.8%** | **85.0%** | **1.45 min** | **13.6%** | 2.6% | **97.8%** | **79.9%** |

**Holiday weekend: trained on UTC Nov 27–28 only, tested on UTC Nov 29 = Sat 4 pm → Sun 4 pm Pacific** (4.57M prediction-minutes)

| predictor | Caltrans accuracy | true-lead accuracy | mean abs. error | @1 min | @30 min |
|---|---|---|---|---|---|
| timetable | 59.2% | 60.4% | 2.85 min | 20.2% | 71.8% |
| AC Transit (official) | 83.0% | 84.0% | 1.52 min | 97.9% | 78.8% |
| **ours: BoostedGated** | **85.4%** | **85.5%** | **1.42 min** | **97.9%** | **86.4%** |

- **Model** (`model/models.py`): LightGBM learns AC Transit's error from single-row
  features (minutes ahead, AC's predicted lateness vs the timetable, stop number, time of
  day, route). In each horizon bucket it hands the prediction back to AC Transit if AC
  Transit did better on held-out training trips. On the holiday weekend that was the last
  minutes. With weekday training data the plain trees beat AC Transit there too, so on Dec 3–4
  the gate cost a little (Caltrans 85.2% vs 84.6% for ungated `Boosted`, same true-lead).
  BoostedGated stays the headline because it was chosen before the test.
- **The metric can be gamed.** Caltrans sizes the band by the prediction's own lead time,
  so predicting later widens the band. Shifting predictions for the Caltrans score alone
  scores higher than our model on Dec 3 (84.9% vs 84.6%) while being worse by honest
  measures (true-lead 83.5% vs 85.8%, error 1.52 vs 1.45 min). So we report the true-lead
  accuracy and the absolute error next to the Caltrans number (`model/shift.py`, `docs/MODEL-LOG.md`).
- **Most of the gain is a lateness correction.** On weekdays AC Transit's predictions run
  about 1.6 min late on average. A per-route, per-horizon median shift (`RouteHorizonBias`)
  already gets to 84.0–84.3% true-lead accuracy; the trees add about 1.5 points, 0.08 min
  less error, and about 5 points at 30 min out. Full tables: `docs/MODEL-LOG.md`.
- **The cost:** "too early" (the rider can miss the bus) more than doubles on weekdays:
  about 1% → 2.2–2.5%.
- **Caveats:** two adjacent weekdays from one week, one training set; a later full week is
  the next test. Ground truth is inferred from GPS, not yet checked by hand.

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
- `model/`: our predictors (band-shift analysis, LightGBM models, per-route / per-horizon breakdown). Results in `docs/MODEL-LOG.md`, interview prep in `docs/STUDY-SHEET.md`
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
