-- Postgres schema for inferred arrivals and daily scores.
--
-- What lives here vs. in S3/Parquet:
--   S3 (raw snapshots) and Parquet (flattened tables, scored predictions) are the
--   bulky, append-only record: ~300k scored predictions per night, millions per day.
--   Postgres holds what the website and analysis query often: one row per inferred
--   arrival, and per-day score COUNTS small enough to chart instantly.
--
-- Scores are stored as counts (minutes, accurate, early, ...), never percentages:
-- counts add up across routes, horizons and days; percentages don't. Any
-- percentage is computed at query time (see the scoreboard view).
--
-- Safe to run repeatedly (IF NOT EXISTS / CREATE OR REPLACE).

CREATE TABLE IF NOT EXISTS runs (
    run_id          bigserial   PRIMARY KEY,
    data_day        date        NOT NULL,              -- UTC day of the archived files
    started_at      timestamptz NOT NULL DEFAULT now(),
    finished_at     timestamptz,
    status          text        NOT NULL DEFAULT 'running'
                    CHECK (status IN ('running', 'done', 'failed')),
    code_version    text        NOT NULL,              -- git commit the job ran
    static_schedule text        NOT NULL,              -- which static GTFS zip was used
    n_arrivals      integer,                           -- arrivals stored (status ok)
    n_unknown       integer                            -- trip-stops we refused to guess
);

-- One row per stop a bus was observed to reach (groundtruth status = ok).
CREATE TABLE IF NOT EXISTS arrivals (
    start_date      date        NOT NULL,              -- GTFS service date of the trip
    trip_id         text        NOT NULL,
    stop_sequence   smallint    NOT NULL,
    vehicle_id      text        NOT NULL,
    stop_id         text        NOT NULL,
    route_id        text,
    arrival_time    timestamptz NOT NULL,
    scheduled_time  timestamptz,
    gap_s           real        NOT NULL,              -- seconds between the bracketing pings
    data_day        date        NOT NULL,
    run_id          bigint      NOT NULL REFERENCES runs ON DELETE CASCADE,
    PRIMARY KEY (start_date, trip_id, stop_sequence, vehicle_id)
);
CREATE INDEX IF NOT EXISTS arrivals_data_day ON arrivals (data_day);
CREATE INDEX IF NOT EXISTS arrivals_stop_time ON arrivals (stop_id, arrival_time);

CREATE TABLE IF NOT EXISTS predictors (
    name        text    PRIMARY KEY,
    description text    NOT NULL,
    is_official boolean NOT NULL DEFAULT false
);
INSERT INTO predictors (name, description, is_official) VALUES
    ('actransit', 'AC Transit''s official GTFS-RT predictions', true),
    ('timetable', 'The published schedule, scored on the same minutes', false)
ON CONFLICT (name) DO NOTHING;

-- Caltrans-style minute-bin counts per day, predictor, route and horizon.
-- minute_bin k = predictions made between k and k-1 minutes before the actual arrival.
CREATE TABLE IF NOT EXISTS daily_scores (
    data_day      date     NOT NULL,
    predictor     text     NOT NULL REFERENCES predictors,
    route_id      text     NOT NULL,
    minute_bin    smallint NOT NULL CHECK (minute_bin BETWEEN 1 AND 30),
    minutes       integer  NOT NULL,     -- bins with >= 1 prediction
    accurate      integer  NOT NULL,     -- latest prediction inside the Caltrans band
    early         integer  NOT NULL,     -- bus came before the band (rider misses it)
    late          integer  NOT NULL,     -- bus came after the band
    complete      integer  NOT NULL,     -- bins with >= 2 predictions
    sum_error_min double precision NOT NULL,  -- for mean error = sum / minutes
    n_predictions integer  NOT NULL,
    run_id        bigint   NOT NULL REFERENCES runs ON DELETE CASCADE,
    PRIMARY KEY (data_day, predictor, route_id, minute_bin),
    CHECK (accurate + early + late = minutes)
);

-- Headline numbers per day and predictor (all routes, all horizons).
CREATE OR REPLACE VIEW scoreboard AS
SELECT data_day,
       predictor,
       sum(minutes)                                              AS minutes,
       round(100.0 * sum(accurate) / nullif(sum(minutes), 0), 1) AS pct_accurate,
       round(100.0 * sum(early)    / nullif(sum(minutes), 0), 1) AS pct_early,
       round(100.0 * sum(late)     / nullif(sum(minutes), 0), 1) AS pct_late,
       round(100.0 * sum(complete) / nullif(sum(minutes), 0), 1) AS pct_complete,
       round((sum(sum_error_min) / nullif(sum(minutes), 0))::numeric, 2) AS mean_error_min
FROM daily_scores
GROUP BY data_day, predictor;
