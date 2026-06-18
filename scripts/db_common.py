"""Shared helpers for the SQL schema/patch workflow.

Connection comes from the DATABASE_URL env var (libpq URL). Default targets a local
Postgres database named `youtube_shorts_agent` over the local socket.

Because the running server here is Postgres 17 (Postgres.app) while the PATH `pg_dump`
may be older, we resolve a version-matched pg_dump (overridable with PG_DUMP).
"""

from __future__ import annotations

import datetime as _dt
import glob
import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DB_DIR = REPO / "db"
SCHEMA_DIR = DB_DIR / "schema"
SAFE_DIR = DB_DIR / "patches" / "safe"
RISK_DIR = DB_DIR / "patches" / "risk"
APPLIED_DIR = DB_DIR / "patches" / "applied"
BASELINE = SCHEMA_DIR / "baseline.sql"
SCHEMA = SCHEMA_DIR / "schema.sql"

DEFAULT_DB_URL = "postgresql:///youtube_shorts_agent"


def database_url() -> str:
    return os.environ.get("DATABASE_URL", DEFAULT_DB_URL)


def timestamp() -> str:
    return _dt.datetime.now().strftime("%Y%m%d%H%M%S")


def _run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    print("+", " ".join(cmd), file=sys.stderr)
    return subprocess.run(cmd, check=True, **kw)


def find_pg_dump() -> str:
    if os.environ.get("PG_DUMP"):
        return os.environ["PG_DUMP"]
    candidates = sorted(
        glob.glob("/Applications/Postgres.app/Contents/Versions/*/bin/pg_dump"),
        reverse=True,
    )
    for c in candidates:
        if os.access(c, os.X_OK):
            return c
    return "pg_dump"


def psql_file(path: Path, dburl: str | None = None) -> None:
    """Run a .sql file, aborting on the first error."""
    _run(["psql", dburl or database_url(), "-v", "ON_ERROR_STOP=1", "-q", "-f", str(path)])


def psql_command(sql: str, dburl: str | None = None) -> None:
    _run(["psql", dburl or database_url(), "-v", "ON_ERROR_STOP=1", "-q", "-c", sql])


def dump_schema(dburl: str | None = None) -> str:
    """Return the current DB schema (DDL only) as SQL text."""
    res = _run(
        [
            find_pg_dump(),
            "--schema-only",
            "--no-owner",
            "--no-privileges",
            "--no-comments",
            dburl or database_url(),
        ],
        capture_output=True,
        text=True,
    )
    return res.stdout


def safe_patches() -> list[Path]:
    return sorted(SAFE_DIR.glob("*.sql"))


def risk_patches() -> list[Path]:
    return sorted(RISK_DIR.glob("*.sql"))
