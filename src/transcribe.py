"""Stage 2 — transcribe the video to word-level timestamped text.

Transcription backend is an open decision (see docs/ARCHITECTURE.md).
"""

from __future__ import annotations

from pathlib import Path

from .models import Word


def transcribe(video_path: Path) -> list[Word]:
    """Return the transcript of `video_path` as timestamped words."""
    raise NotImplementedError("transcribe() — pending implementation")
