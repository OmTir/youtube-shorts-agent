#!/usr/bin/env python3
"""Rebuild db/schema/schema.sql from the baseline + all safe patches (in order).

    python scripts/build_schema.py

schema.sql is the single source of truth applied by apply_db.py. It is generated —
do not edit it by hand; edit baseline.sql or add a safe patch instead.
"""

from __future__ import annotations

import db_common as db


def main() -> None:
    parts: list[str] = [
        "-- ============================================================\n"
        "-- GENERATED FILE — do not edit by hand.\n"
        "-- Built by scripts/build_schema.py from baseline.sql + safe patches.\n"
        "-- ============================================================\n",
        db.BASELINE.read_text(encoding="utf-8"),
    ]

    patches = db.safe_patches()
    for p in patches:
        parts.append(f"\n-- ----- safe patch: {p.name} -----\n")
        parts.append(p.read_text(encoding="utf-8"))

    db.SCHEMA.write_text("\n".join(parts).rstrip() + "\n", encoding="utf-8")
    print(f"Wrote {db.SCHEMA} (baseline + {len(patches)} safe patch(es))")


if __name__ == "__main__":
    main()
