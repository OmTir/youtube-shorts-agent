"""Stage 4 — cut a segment and reframe it to vertical 9:16.

ffmpeg conventions live in .claude/rules/video-processing.md.
"""

from __future__ import annotations

from pathlib import Path

from .models import Segment

OUTPUT_DIR = Path("output")


def cut_and_reframe(
    video_path: Path, segment: Segment, out_dir: Path = OUTPUT_DIR
) -> Path:
    """Trim `segment` from `video_path`, reframe to 1080x1920, return the clip path."""
    raise NotImplementedError("cut_and_reframe() — pending implementation")
