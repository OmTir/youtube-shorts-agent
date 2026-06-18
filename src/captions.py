"""Stage 5 — burn captions into a clip using the segment's word timings.

Caption style is an open decision (see docs/ARCHITECTURE.md).
"""

from __future__ import annotations

from pathlib import Path

from .models import Segment


def add_captions(clip_path: Path, segment: Segment) -> Path:
    """Burn captions onto `clip_path` and return the captioned clip path."""
    raise NotImplementedError("add_captions() — pending implementation")
