#!/usr/bin/env python3
"""Apply one risk (destructive) patch, then refresh schema.sql + baseline.sql from the live DB.

    python scripts/apply_risk_patch.py --file 20260223153000_rename_table.sql

Workflow:
  1. Apply db/patches/risk/<file> to the database.
  2. Dump the live DB schema and write it as the NEW baseline.sql (the risk change is now baked in).
  3. Archive the consumed risk patch AND all current safe patches into db/patches/applied/
     (they are now part of the baseline).
  4. Rebuild schema.sql from the refreshed baseline (no pending safe patches => schema.sql == baseline).

After this, use `apply_db.py --reset` to recreate from the snapshot on a fresh DB.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys

import build_schema
import db_common as db


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--file", required=True, help="risk patch filename inside db/patches/risk/")
    args = ap.parse_args()

    patch = db.RISK_DIR / args.file
    if not patch.exists():
        raise SystemExit(f"Risk patch not found: {patch}")

    print(f"Applying RISK patch {patch.name} to {db.database_url()} …")
    db.psql_file(patch)

    print("Refreshing baseline.sql from the live database …")
    try:
        dump = db.dump_schema()
    except subprocess.CalledProcessError as exc:
        print("pg_dump failed — patch applied but schema NOT refreshed.", file=sys.stderr)
        raise SystemExit(exc.returncode) from exc

    header = (
        "-- ============================================================\n"
        f"-- baseline.sql refreshed from live DB after risk patch: {patch.name}\n"
        f"-- {db.timestamp()}\n"
        "-- ============================================================\n\n"
    )
    db.BASELINE.write_text(header + dump, encoding="utf-8")

    # Archive consumed patches: this risk patch + all safe patches now folded into the baseline.
    db.APPLIED_DIR.mkdir(parents=True, exist_ok=True)
    consumed = [patch, *db.safe_patches()]
    for p in consumed:
        shutil.move(str(p), str(db.APPLIED_DIR / p.name))
        print(f"  archived {p.name}")

    build_schema.main()  # schema.sql == new baseline (no pending safe patches)
    print("Risk patch applied and schema refreshed.")


if __name__ == "__main__":
    main()
