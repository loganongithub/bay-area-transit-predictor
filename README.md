# Bay Area transit arrival predictor

Goal: predict AC Transit (later BART) arrival times more accurately than the
official real-time predictions, scored with Caltrans' GTFS-RT
prediction-accuracy definition, and publish a live public scoreboard of both.

Status: **Phases 0–3 running.** The logger archives 24/7 on EC2 → S3. Every
night a k3s CronJob infers actual arrivals, scores AC Transit and the timetable
with the Caltrans metric, and loads Postgres. Email alarms cover a stopped logger
or a missed night. **Phase 4** (our own model) has a test bench ready:
`docs/BENCH.md`.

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
