"""Orchestrates the full pipeline: URL -> finished shorts in output/.

Wires the stages together. Each stage is idempotent so a re-run resumes cheaply.
"""

from __future__ import annotations

from pathlib import Path

from . import captions, clip, download, highlights, transcribe


def run(url: str, max_clips: int = 5) -> list[Path]:
    """Run the end-to-end pipeline and return paths to the finished clips."""
    video = download.download(url)
    words = transcribe.transcribe(video)
    segments = highlights.select_highlights(words, max_clips=max_clips)

    results: list[Path] = []
    for segment in segments:
        raw = clip.cut_and_reframe(video, segment)
        finished = captions.add_captions(raw, segment)
        results.append(finished)
    return results
