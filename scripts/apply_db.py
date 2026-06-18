#!/usr/bin/env python3
"""Apply db/schema/schema.sql to the database (idempotent).

    python scripts/apply_db.py            # apply schema.sql in place
    python scripts/apply_db.py --reset    # drop public schema, then apply (DESTROYS DATA)

Connection: DATABASE_URL (default postgresql:///youtube_shorts_agent).
"""

from __future__ import annotations

import argparse

import db_common as db


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--reset", action="store_true", help="drop and recreate the public schema first")
    args = ap.parse_args()

    if not db.SCHEMA.exists():
        raise SystemExit("schema.sql not found — run: python scripts/build_schema.py")

    if args.reset:
        print(f"Resetting public schema on {db.database_url()} …")
        db.psql_command("DROP SCHEMA IF EXISTS public CASCADE; CREATE SCHEMA public;")

    print(f"Applying {db.SCHEMA.name} to {db.database_url()} …")
    db.psql_file(db.SCHEMA)
    print("Done.")


if __name__ == "__main__":
    main()
