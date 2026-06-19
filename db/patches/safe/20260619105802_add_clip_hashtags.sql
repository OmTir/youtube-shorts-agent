-- SAFE patch: add clip hashtags
-- Created: 20260619105802
-- Additive & idempotent ONLY (CREATE ... IF NOT EXISTS, ADD COLUMN IF NOT EXISTS, etc.).
-- Folded into db/schema/schema.sql by `python scripts/build_schema.py`.

-- e.g. ALTER TABLE jobs ADD COLUMN IF NOT EXISTS note TEXT;

ALTER TABLE clips ADD COLUMN IF NOT EXISTS hashtags TEXT[];
