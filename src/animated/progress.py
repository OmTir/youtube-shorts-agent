"""NDJSON progress protocol — identical to pipeline_web.py / make_short.py.

Every stage reports through ``emit()`` so the same Next.js SSE route (and CLI) can stream
progress. Lines are one JSON object per line, flushed immediately. stderr stays free for
library diagnostics; stdout is the structured event stream.
"""

from __future__ import annotations

import json
import sys
from typing import NoReturn


def emit(obj: dict) -> None:
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


def progress(stage: str, label: str, pct: int) -> None:
    emit({"type": "progress", "stage": stage, "label": label, "pct": pct})


def log(message: str) -> None:
    emit({"type": "log", "message": message})


def fail(message: str) -> NoReturn:
    emit({"type": "error", "message": message})
    sys.exit(1)
