# Database — tracking & analytics

Every pipeline run is recorded in PostgreSQL for reporting and analysis: which URL, how many
shorts were generated, per-stage timing, and — on failure — the exact stage and error message.

Recording is **best-effort**: if Postgres is down, the pipeline still runs and just skips logging.

## Connection
Set `DATABASE_URL` (libpq URL). Default: `postgresql:///youtube_shorts_agent` (local socket).
```bash
createdb youtube_shorts_agent           # one time
python scripts/build_schema.py          # generate db/schema/schema.sql
python scripts/apply_db.py              # create tables/views
```

## Schema (see [schema/baseline.sql](schema/baseline.sql))
| Table         | Purpose                                                                 |
|---------------|-------------------------------------------------------------------------|
| `jobs`        | one row per run: url, status (pending/running/succeeded/failed), model, clips_generated, failed_stage, error_type/message, timings |
| `job_stages`  | one row per stage (download/transcribe/highlights/render): status, pct, duration |
| `clips`       | one row per rendered clip: index, title, file, url, duration, dimensions |
| `job_errors`  | detailed failure log (incl. per-clip render failures) for debugging      |
| `job_events`  | raw event stream (every progress/log/clip line as JSONB) for replay      |

Analytics views: `v_job_summary`, `v_daily_stats`, `v_url_stats`, `v_stage_performance`, `v_error_summary`.

```sql
SELECT * FROM v_daily_stats;        -- jobs/day, success rate, avg clips, avg runtime
SELECT * FROM v_error_summary;      -- most common failures by stage/type
SELECT * FROM v_url_stats;          -- per-URL run history
```

## Schema SQL workflow (safe / risk patches)
Single source of truth: `db/schema/schema.sql` (generated) = `baseline.sql` + `patches/safe/*.sql`.

```bash
# create a safe (additive, idempotent) patch
python scripts/create_patch.py --type safe --name "add_customer_note"

# create a risk (destructive) patch
python scripts/create_patch.py --type risk --name "rename_tickets_table"

# rebuild schema.sql from baseline + safe patches
python scripts/build_schema.py

# apply schema.sql (idempotent)
python scripts/apply_db.py

# reset schema then apply (DESTROYS DATA)
python scripts/apply_db.py --reset

# apply ONE risk patch, then refresh baseline.sql + schema.sql from the live DB
python scripts/apply_risk_patch.py --file 20260223153000_rename_tickets_table.sql
```

**Safe patches** must be idempotent (`... IF NOT EXISTS`); they are concatenated into `schema.sql`.
**Risk patches** are applied one at a time; afterwards `baseline.sql` is re-dumped from the live DB
and the consumed safe + risk patches are archived to `patches/applied/`. After a risk refresh,
`schema.sql` is a DB snapshot — recreate with `apply_db.py --reset`.

> Note: the running server is Postgres 17 (Postgres.app). The scripts auto-select a v17 `pg_dump`
> from `/Applications/Postgres.app/...` (override with `PG_DUMP`).
