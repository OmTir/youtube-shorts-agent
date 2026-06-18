"""Stage 1 — download the source video from a YouTube URL into input/.

Implementation pending (see docs/ARCHITECTURE.md open decisions). Will wrap yt-dlp.
"""

from __future__ import annotations

from pathlib import Path

INPUT_DIR = Path("input")


def download(url: str, out_dir: Path = INPUT_DIR) -> Path:
    """Download `url` to `out_dir` and return the local video path.

    Idempotent: if the video already exists locally, return it without re-downloading.
    """
    raise NotImplementedError("download() — pending implementation")
