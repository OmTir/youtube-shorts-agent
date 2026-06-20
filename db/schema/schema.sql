-- ============================================================
-- GENERATED FILE — do not edit by hand.
-- Built by scripts/build_schema.py from baseline.sql + safe patches.
-- ============================================================

-- ============================================================================
-- YouTube Shorts Agent — baseline schema
-- ----------------------------------------------------------------------------
-- This is the hand-maintained, IDEMPOTENT baseline. It is the starting point
-- from which db/schema/schema.sql is built (baseline + safe patches).
-- Safe patches (db/patches/safe/*.sql) must also be idempotent.
-- Apply with: python scripts/apply_db.py
-- ============================================================================

CREATE EXTENSION IF NOT EXISTS pgcrypto;  -- gen_random_uuid()

-- ----------------------------------------------------------------------------
-- jobs: one row per pipeline run (one YouTube URL submission)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS jobs (
    id                  BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    job_key             TEXT        NOT NULL UNIQUE,           -- orchestrator job dir, e.g. "job-ab12cd34"
    youtube_url         TEXT        NOT NULL,
    requested_max_clips INTEGER     NOT NULL DEFAULT 5,
    status              TEXT        NOT NULL DEFAULT 'pending'
                        CHECK (status IN ('pending','running','succeeded','failed','canceled')),
    source              TEXT        NOT NULL DEFAULT 'web'     -- web | cli
                        CHECK (source IN ('web','cli')),
    video_title         TEXT,
    video_duration_sec  NUMERIC(10,2),
    source_path         TEXT,
    model_used          TEXT,
    clips_generated     INTEGER     NOT NULL DEFAULT 0,
    failed_stage        TEXT        CHECK (failed_stage IN ('download','transcribe','highlights','render')),
    error_type          TEXT,
    error_message       TEXT,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    started_at          TIMESTAMPTZ,
    finished_at         TIMESTAMPTZ,
    duration_ms         BIGINT GENERATED ALWAYS AS
                        (((EXTRACT(EPOCH FROM (finished_at - started_at))) * 1000)::bigint) STORED
);

CREATE INDEX IF NOT EXISTS idx_jobs_status      ON jobs (status);
CREATE INDEX IF NOT EXISTS idx_jobs_created_at  ON jobs (created_at DESC);
CREATE INDEX IF NOT EXISTS idx_jobs_youtube_url ON jobs (youtube_url);

-- ----------------------------------------------------------------------------
-- job_stages: one row per stage per job (download/transcribe/highlights/render)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS job_stages (
    id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    job_id      BIGINT      NOT NULL REFERENCES jobs (id) ON DELETE CASCADE,
    stage       TEXT        NOT NULL
                CHECK (stage IN ('download','transcribe','highlights','render')),
    status      TEXT        NOT NULL DEFAULT 'running'
                CHECK (status IN ('running','succeeded','failed','skipped')),
    pct         NUMERIC(5,2),
    message     TEXT,
    started_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at TIMESTAMPTZ,
    duration_ms BIGINT GENERATED ALWAYS AS
                (((EXTRACT(EPOCH FROM (finished_at - started_at))) * 1000)::bigint) STORED,
    UNIQUE (job_id, stage)
);

CREATE INDEX IF NOT EXISTS idx_job_stages_job_id ON job_stages (job_id);

-- ----------------------------------------------------------------------------
-- clips: one row per rendered short clip
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS clips (
    id              BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    job_id          BIGINT      NOT NULL REFERENCES jobs (id) ON DELETE CASCADE,
    clip_index      INTEGER     NOT NULL,
    title           TEXT,
    file_name       TEXT        NOT NULL,
    url             TEXT,
    start_sec       NUMERIC(10,2),
    end_sec         NUMERIC(10,2),
    duration_sec    NUMERIC(10,2),
    width           INTEGER,
    height          INTEGER,
    has_captions    BOOLEAN     NOT NULL DEFAULT FALSE,
    file_size_bytes BIGINT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (job_id, clip_index)
);

CREATE INDEX IF NOT EXISTS idx_clips_job_id ON clips (job_id);

-- ----------------------------------------------------------------------------
-- job_errors: detailed failure log (a job may log several, e.g. per-clip)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS job_errors (
    id            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    job_id        BIGINT      REFERENCES jobs (id) ON DELETE CASCADE,
    stage         TEXT,
    error_type    TEXT,
    error_message TEXT        NOT NULL,
    detail        TEXT,                                       -- traceback / stderr snippet
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_job_errors_job_id ON job_errors (job_id);
CREATE INDEX IF NOT EXISTS idx_job_errors_type   ON job_errors (error_type);

-- ----------------------------------------------------------------------------
-- job_events: raw event stream (every progress/log line) for replay & analysis
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS job_events (
    id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    job_id      BIGINT      REFERENCES jobs (id) ON DELETE CASCADE,
    event_type  TEXT        NOT NULL,                         -- progress | log | clip | done | error | job
    stage       TEXT,
    message     TEXT,
    pct         NUMERIC(5,2),
    payload     JSONB,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_job_events_job_id     ON job_events (job_id);
CREATE INDEX IF NOT EXISTS idx_job_events_created_at ON job_events (created_at DESC);

-- ============================================================================
-- Analytics views
-- ============================================================================
CREATE OR REPLACE VIEW v_job_summary AS
SELECT j.id,
       j.job_key,
       j.youtube_url,
       j.status,
       j.source,
       j.model_used,
       j.video_title,
       j.video_duration_sec,
       j.requested_max_clips,
       j.clips_generated,
       j.failed_stage,
       j.error_type,
       j.error_message,
       j.created_at,
       j.finished_at,
       round(j.duration_ms / 1000.0, 1) AS duration_sec
FROM jobs j;

CREATE OR REPLACE VIEW v_daily_stats AS
SELECT date_trunc('day', created_at)::date                                   AS day,
       count(*)                                                              AS total_jobs,
       count(*) FILTER (WHERE status = 'succeeded')                          AS succeeded,
       count(*) FILTER (WHERE status = 'failed')                             AS failed,
       round(100.0 * count(*) FILTER (WHERE status = 'succeeded')
             / NULLIF(count(*) FILTER (WHERE status IN ('succeeded','failed')), 0), 1) AS success_rate_pct,
       coalesce(sum(clips_generated), 0)                                     AS total_clips,
       round(avg(clips_generated) FILTER (WHERE status = 'succeeded'), 2)    AS avg_clips_per_success,
       round(avg(duration_ms / 1000.0) FILTER (WHERE status = 'succeeded'), 1) AS avg_runtime_sec
FROM jobs
GROUP BY 1
ORDER BY 1 DESC;

CREATE OR REPLACE VIEW v_url_stats AS
SELECT youtube_url,
       count(*)                                       AS runs,
       count(*) FILTER (WHERE status = 'succeeded')   AS successes,
       count(*) FILTER (WHERE status = 'failed')      AS failures,
       coalesce(sum(clips_generated), 0)              AS total_clips,
       max(created_at)                                AS last_run_at
FROM jobs
GROUP BY youtube_url
ORDER BY runs DESC;

CREATE OR REPLACE VIEW v_stage_performance AS
SELECT stage,
       count(*)                                     AS runs,
       count(*) FILTER (WHERE status = 'succeeded') AS succeeded,
       count(*) FILTER (WHERE status = 'failed')    AS failed,
       round(avg(duration_ms / 1000.0), 1)          AS avg_sec,
       round(max(duration_ms / 1000.0), 1)          AS max_sec
FROM job_stages
GROUP BY stage
ORDER BY stage;

CREATE OR REPLACE VIEW v_error_summary AS
SELECT coalesce(stage, '(unknown)')      AS stage,
       coalesce(error_type, '(unknown)') AS error_type,
       count(*)                          AS occurrences,
       max(created_at)                   AS last_seen_at
FROM job_errors
GROUP BY 1, 2
ORDER BY occurrences DESC;


-- ----- safe patch: 20260619105802_add_clip_hashtags.sql -----

-- SAFE patch: add clip hashtags
-- Created: 20260619105802
-- Additive & idempotent ONLY (CREATE ... IF NOT EXISTS, ADD COLUMN IF NOT EXISTS, etc.).
-- Folded into db/schema/schema.sql by `python scripts/build_schema.py`.

-- e.g. ALTER TABLE jobs ADD COLUMN IF NOT EXISTS note TEXT;

ALTER TABLE clips ADD COLUMN IF NOT EXISTS hashtags TEXT[];


-- ----- safe patch: 20260619190851_add_clip_transcripts.sql -----

-- SAFE patch: add_clip_transcripts
-- Created: 20260619190851
-- Additive & idempotent ONLY (CREATE ... IF NOT EXISTS, ADD COLUMN IF NOT EXISTS, etc.).
-- Folded into db/schema/schema.sql by `python scripts/build_schema.py`.

-- One transcript per short: the exact narration that is spoken AND burned in as captions,
-- linked to the video (job_id) and the short (clip_index). Stored so the script/grammar
-- (e.g. Hindi) can be reviewed after generation.
CREATE TABLE IF NOT EXISTS clip_transcripts (
    id           BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    job_id       BIGINT      NOT NULL REFERENCES jobs (id) ON DELETE CASCADE,
    clip_index   INTEGER     NOT NULL,
    lang         TEXT        NOT NULL DEFAULT 'en',
    title        TEXT,
    narration    TEXT        NOT NULL,
    lines        TEXT[],
    word_count   INTEGER,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (job_id, clip_index)
);

CREATE INDEX IF NOT EXISTS idx_clip_transcripts_job_id ON clip_transcripts (job_id);
