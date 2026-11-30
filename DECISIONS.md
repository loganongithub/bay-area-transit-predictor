# Decisions

One line per decision: what was chosen, over what, and why.

## Phase 0: logger

- 2026-11-21 Archive raw protobuf bytes, not parsed rows: a parser bug can be fixed and re-run later; lost bytes can't be recovered.
- 2026-11-21 Log BART from day one even though analysis starts with AC Transit: it costs ~1 GB/month and no API quota, and missed history is gone for good.
- 2026-11-21 Logger is stdlib-only Python under systemd, not Docker/k8s yet: fewest moving parts for the one component that must never stop; it moves to a container in phase 3.
- 2026-11-21 Logger runs on its own small EC2 instance, separate from the future k3s cluster: experimenting with Kubernetes must never be able to interrupt data collection.
- 2026-11-21 Write to local disk, then `aws s3 mv` every 10 min, over uploading inside the logger: an S3 outage can't block or crash polling, and files only leave disk after a successful upload.
- 2026-11-21 Atomic write (tmp file + rename): the uploader can never ship a half-written snapshot.
- 2026-11-21 Poll each 511 feed every 150 s (48 req/h) under the 60 req/h default: leaves headroom so we never hit 429s; drop to 30 s once the limit is raised.
- 2026-11-21 Target 30 s polling long-term: the Caltrans metric bins predictions per minute and counts a minute "complete" only with ≥2 predictions, so 60 s polling can't measure completeness.
- 2026-11-21 Timestamp files by our receive time (UTC), keep feed header timestamp inside the bytes: lets us detect stale/duplicate feed snapshots later.
- 2026-11-21 EC2 instance role instead of access keys on the server: no long-lived secret to leak; permissions limited to PutObject on one bucket prefix.
- 2026-11-21 Session Manager instead of SSH, no inbound ports: nothing on the server is reachable from the internet, and no key files to manage on Windows.
- 2026-11-21 t4g.micro (ARM) over t3.micro: cheaper for the same job; the logger has no native dependencies, so ARM doesn't matter.
- 2026-11-22 Provision with AWS CLI scripts instead of console clicking: reproducible, re-runnable, and the script doubles as documentation of every resource; full Terraform is overkill for five resources.
- 2026-11-22 EC2 user data bootstraps the server on first boot (clone repo, write config, run setup.sh): a replacement server is one command, not a manual checklist.
- 2026-11-22 511 key lives in SSM Parameter Store (SecureString), pulled onto the server by a script: never in git, user data, or shell history; rotating it is one command.
- 2026-11-22 Remote health checks via SSM send-command: inspect the server from the laptop without opening any inbound port.
- 2026-11-22 $10/month AWS Budget alert created by the provisioning script: catches runaway costs early on a student budget.
- 2026-11-23 Region us-east-2 (Ohio), not us-west-2: this AWS free-plan account's organization policy denies every other region; latency to the feeds is irrelevant for 30 s polling.
- 2026-11-23 RISK: free-plan account access ends 2027-05-22 (or when $100 credits run out). Before then, upgrade the plan or copy the S3 archive to a paid account, or the logger stops and the archive may become inaccessible.
- 2026-11-26 AC Transit's own API (api.actransit.org) at 30 s is the primary AC Transit source, with 511 kept at 150 s as backup: 511 never raised its 60 req/hour cap, and 150 s vehicle positions would make ground-truth arrival times blurrier than the Caltrans accuracy band near arrival. It's also the original source 511 republishes.
- 2026-11-26 The two AC Transit API feeds are offset by half an interval (15 s): never two simultaneous requests to an API with no published rate limit.
- 2026-11-26 Keep logging 511 alongside the AC Transit API: it costs nothing, covers outages of either source, and lets us check the two feeds agree.
- 2026-11-26 Diagnosed intermittent 401s from the new AC Transit token with a paced 1 req/min test over an hour (53/53 OK): the token was too new and still propagating, not rate limiting.
- 2026-11-27 Archive all three static GTFS schedules (AC Transit API, 511 AC, BART) separately: AC Transit's API and 511 share trip IDs but use completely different stop IDs (0 of 1,409 matched), so each realtime feed can only be joined to its own source's schedule.
- 2026-11-27 Save a static schedule only when its SHA-256 changes, checked daily: schedules change a few times a year, and each day's realtime data must join to the schedule active that day.
- 2026-11-27 Static archiver reuses the realtime pipeline (raw/ + atomic rename + the same S3 uploader) instead of its own upload path: one mechanism to trust and monitor.
- 2026-11-27 Unit tests with pytest for the logger and static archiver: file naming, atomic writes, key redaction and change detection are exactly the bugs that would silently corrupt the archive.
- 2026-11-27 Flatten snapshots into Parquet (one file per feed per day) for analysis instead of re-parsing protobuf each time: columnar, compressed (zstd), typed, and loads straight into pandas. Raw .pb.gz stays the source of truth; Parquet can always be regenerated.
- 2026-11-27 Extractor keeps unset protobuf fields as nulls, not 0, and keeps trips with zero stop predictions as one row: "missing" and "zero" mean different things for ground truth.
- 2026-11-27 Explicit Parquet schemas: every day's file has identical columns and types even if a field is always null that day, so files concatenate cleanly.

## Tooling

- 2026-11-22 Inspector uses Google's official `gtfs-realtime-bindings` instead of a hand-written decoder: the schema is standard and maintained; hand-decoding protobuf adds bugs and no insight.
- 2026-11-22 Analysis dependencies are pinned in requirements.txt, and the logger stays stdlib-only: a library upgrade on the server can never break data collection.
- 2026-11-22 Inspector prints Bay Area local time, while files are stored in UTC: humans reason about "the 8:15 bus"; storage avoids daylight-saving ambiguity.

## Phase 1: ground truth

- 2026-11-27 Arrival = the bus reaching r meters before the stop, measured along the route (not a circle around the stop): a circle fires for buses on parallel or cross streets; distance along the route compares directly with stop_times.shape_dist_traveled.
- 2026-11-27 Arrival is never taken from the feed's own signals (stop dropping out of trip updates, STOPPED_AT): those come from the predictor being scored, so its errors would grade themselves as zero.
- 2026-11-27 Ping time = position_timestamp, not when we received it: fixes are a median of 25 s old on arrival.
- 2026-11-27 Snapping uses a flat local (equirectangular) projection per shape: under 1 m of error at route scale, far below GPS noise, and it allows plain 2-D vector math.
- 2026-11-27 project() takes an optional min/max distance window: shapes that pass the same street twice need to know roughly where the bus was to snap to the right pass.
- 2026-11-27 Arrival radius R = 25 m along the route: about GPS error; bigger would shift every arrival early by R / speed.
- 2026-11-27 Pings over 50 m from the shape are off route and ignored: in the data these are buses driving to the first stop or labelled with the wrong trip.
- 2026-11-27 No arrival is recorded when the bracketing pings are over 90 s apart: a missing value is better than a guessed one, since every score depends on it.
- 2026-11-27 The tracked position never moves backwards along the route: buses don't reverse, so backward steps are jitter.
- 2026-11-27 A vehicle-trip whose median arrival is over 60 min off schedule is flagged as a stale trip label and not scored: the feed sometimes keeps a trip on a bus hours after it ran (a 3:16 pm trip seen at 12:17 am); judging the whole trip means one very late stop can't trigger it.
- 2026-11-27 Scheduled times are converted with the GTFS rule "noon minus 12 h" in absolute seconds: Python's aware-datetime subtraction is wall-clock and is off by an hour on DST change days.

## Phase 2: scoring

- 2026-11-27 Accuracy band is Caltrans' exactly (-ln(T+1.3) < actual - predicted < ln(T+1.5), minutes): the headline claim must be comparable to the state's published numbers.
- 2026-11-27 One-minute bins by minutes before the actual arrival, instead of Caltrans' overlapping 2-minute windows: simpler to state and reproduce; the band, the 30-minute horizon and the >= 2 predictions completeness rule are unchanged.
- 2026-11-27 A bin's verdict uses its latest prediction: that is what a rider checking at the end of that minute would see.
- 2026-11-27 A prediction counts once per trip_update_timestamp: polling an unchanged prediction twice is not two predictions.
- 2026-11-27 Every predictor is scored on exactly the minutes the official feed had a prediction for: comparing on different sets of minutes would not be a fair race.
- 2026-11-27 The timetable is scored as a baseline predictor: any model that can't beat the schedule is worthless, and it shows how much the official feed adds.
- 2026-11-28 Ground truth is cross-checked against Caltrans' published AC Transit stop metrics (mean error and bus-catch likelihood, weighted by prediction count): an independent party's numbers are the cheapest check that our arrival times aren't systematically shifted.

## Phase 3: storage and infrastructure

- 2026-11-28 Postgres stores inferred arrivals and per-day score counts; raw snapshots and per-prediction scores stay in S3/Parquet: millions of scored predictions a day would swamp a small database, and nothing interactive needs them row by row.
- 2026-11-28 daily_scores stores counts (minutes, accurate, early, late, complete, error sum) per route and minute bin, never percentages: counts add up across routes, horizons and days; percentages are computed at query time in the scoreboard view.
- 2026-11-28 Only arrivals we actually inferred (status ok) go in Postgres; unknowns are counted on the run row: they are about a third of rows and carry no time to query.
- 2026-11-28 Every load is one transaction that replaces the whole day (run row deleted, rows cascade): a crash never leaves a half-loaded day, and rerunning a day never duplicates it.
- 2026-11-28 Bulk insert uses COPY into a temp table, then INSERT ... ON CONFLICT: COPY is the fast path but can't handle a trip crossing UTC midnight showing up in two days' files.
- 2026-11-28 Each run records the git commit and static schedule used: a score is only meaningful alongside the code and schedule that produced it.
- 2026-11-28 Two images, logger and pipeline: the logger stays stdlib-only and tiny (178 MB) so a pandas/pyarrow upgrade can never break data collection; the pipeline (708 MB) carries the analysis stack.
- 2026-11-28 Both images run as an unprivileged user (uid 10001): a bug or compromised dependency can't modify the rest of the container.
- 2026-11-28 Pipeline Dockerfile copies requirements and installs them before copying code: code edits rebuild only the cheap layers; the slow pip install stays cached.
- 2026-11-28 .dockerignore is an allowlist: only the files the images need are sent to Docker, so .env (API keys), data/ and .git can never end up in an image.
- 2026-11-28 The git commit is baked into the pipeline image as CODE_VERSION: there's no git inside the container, and every run must record what code produced it.
- 2026-11-28 The daily job can fetch its own day from S3 (--from-s3, boto3) instead of relying on the laptop's aws CLI: it has to run unattended in the cloud.
- 2026-11-28 Local compose stack (Postgres + pipeline + optional logger) uses throwaway dev credentials and binds Postgres to 127.0.0.1 only; real credentials come from cluster secrets later.
- 2026-11-28 Laptop-only boto3[crt] dependency: needed for `aws login` sessions; the cloud uses an IAM role and doesn't need it.
- 2026-11-28 The S3 fetch downloads with 32 parallel threads: a day is ~5,800 small files and one at a time took ~20 min; in parallel it takes under a minute.
- 2026-11-28 Extraction writes Parquet in 20-snapshot batches: a full day is ~21.7 million trip-update rows and building them all first took 23.7 GB of memory.
- 2026-11-28 Scoring streams through the day in 300k-row chunks and finalizes a trip-stop's minute bins two hours after its arrival, keeping only per-route counts: full-day peak memory fell from 3.0 GB to 0.9 GB with identical results, small enough for a 2 GB server.
- 2026-11-28 Chunks are merged by subtracting a bin's count when its first prediction equals the previous chunk's last: the same unchanged prediction polled on both sides of a chunk boundary must count once.
- 2026-11-28 Logger stays on systemd while Postgres and the daily job move to k3s: it's the only irreplaceable piece, so it moves last, after running both side by side.
- 2026-11-28 Server resized from t4g.micro to t4g.small (2 GB) plus a 2 GB swap file, budget alert raised to $20: k3s + Postgres + the nightly job peak near 2 GB; t4g.medium would double the bill for headroom used one hour a day.
- 2026-11-28 k3s runs without Traefik and ServiceLB: nothing is served to the internet yet, and each costs memory on a 2 GB box.
- 2026-11-28 Images are pulled from ECR through kubelet's ecr-credential-provider using the instance role: ECR tokens expire every 12 h, so a static pull secret would silently break.
- 2026-11-28 ECR tags are immutable and are the git commit: a tag always means the same code, and the job's recorded CODE_VERSION matches the image.
- 2026-11-29 Alerts are heartbeat alarms (uploader snapshots per run, nightly job days loaded) where missing data counts as failure: a dead server sends nothing, so silence itself must alarm.
- 2026-11-29 pipeline.daily takes several days and deletes each day's files after scoring: a backfill reuses the nightly job's exact image and settings and fits its 3 Gi scratch volume.
- 2026-11-28 The DB password is generated once into SSM Parameter Store (SecureString) and the k8s Secret is built from it on the server: it never touches git or disk on the laptop, and survives a cluster rebuild.

## Phase 4: model

- 2026-11-29 The bench's examples are exactly the predictions the scoreboard scores (same rows, same dedup): a model's number is directly comparable to AC Transit's and the timetable's, on the same minutes.
- 2026-11-29 A model corrects or replaces AC Transit's prediction row by row: it predicts at the same moments AC Transit did, so "beating AC Transit" can't come from choosing easier moments.
- 2026-11-29 Train/test split by whole days, test strictly after train: predictions within a day are highly correlated, and a model in use only ever has the past.
- 2026-11-29 The bench enforces no lookahead by re-predicting with later rows removed: a model that peeks at later AC Transit predictions for the same stop would look brilliant and be useless live.
- 2026-11-29 Models use only single-row features, never other rows of the same trip-stop: the bench keeps only predictions made <=30 min before the real arrival, so "first row seen" would leak the answer (a leak the lookahead check can't see).
- 2026-11-29 The bench also reports mean absolute error and accuracy with the band sized by the real time to arrival: under Caltrans' own T (from the prediction), predicting later widens the band, so the headline score can rise without the prediction getting better.
- 2026-11-29 Boosted model = LightGBM (L1 loss) on AC Transit's error, then a per-horizon band shift fit on held-out whole trips: trees aim at the median, the shift aims at the band; reported both with and without the shift.
- 2026-11-29 LightGBM via its native API, not the scikit-learn wrapper: one fewer dependency for the same model.
