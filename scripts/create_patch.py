#!/usr/bin/env python3
"""Create a timestamped SQL patch file.

    python scripts/create_patch.py --type safe --name "add_customer_note"
    python scripts/create_patch.py --type risk --name "rename_tickets_table"

safe  -> additive, non-destructive, IDEMPOTENT changes (folded into schema.sql by build_schema.py)
risk  -> destructive/irreversible changes (applied one at a time via apply_risk_patch.py)
"""

from __future__ import annotations

import argparse
import re

import db_common as db

SAFE_TEMPLATE = """\
-- SAFE patch: {name}
-- Created: {ts}
-- Additive & idempotent ONLY (CREATE ... IF NOT EXISTS, ADD COLUMN IF NOT EXISTS, etc.).
-- Folded into db/schema/schema.sql by `python scripts/build_schema.py`.

-- e.g. ALTER TABLE jobs ADD COLUMN IF NOT EXISTS note TEXT;
"""

RISK_TEMPLATE = """\
-- RISK patch: {name}
-- Created: {ts}
-- Destructive / irreversible (DROP, RENAME, type changes, data backfills).
-- Apply with: python scripts/apply_risk_patch.py --file {fname}
-- Afterwards schema.sql + baseline.sql are refreshed from the live DB.

BEGIN;

-- e.g. ALTER TABLE tickets RENAME TO requests;

COMMIT;
"""


def slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
    return s or "patch"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--type", required=True, choices=["safe", "risk"])
    ap.add_argument("--name", required=True)
    args = ap.parse_args()

    ts = db.timestamp()
    fname = f"{ts}_{slug(args.name)}.sql"
    target_dir = db.SAFE_DIR if args.type == "safe" else db.RISK_DIR
    target_dir.mkdir(parents=True, exist_ok=True)
    path = target_dir / fname

    template = SAFE_TEMPLATE if args.type == "safe" else RISK_TEMPLATE
    path.write_text(template.format(name=args.name, ts=ts, fname=fname), encoding="utf-8")
    print(path)


if __name__ == "__main__":
    main()
