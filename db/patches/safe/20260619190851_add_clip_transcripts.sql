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
