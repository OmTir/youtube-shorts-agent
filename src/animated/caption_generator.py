"""Step 7 — Caption generation.

Captions are timed from the KNOWN narration text (correct in any language) rather than by
re-transcribing the TTS — the same approach make_short uses. Each scene's narration is
split into short, punchy caption chunks and timed proportionally across the scene's
duration. Produces:

  * per-scene timed lines (relative to the scene) for burning during compose, and
  * a single ``captions/final.srt`` with absolute timings for the whole video.

Word-level karaoke timing (via Whisper on the English voiceover) is a Phase 3 refinement.

Entry: ``scene_caption_lines(scene)`` and ``write_srt(scenes, path)``.
"""

from __future__ import annotations

import re
from pathlib import Path

# Keep caption chunks short so they read fast on a phone — Shorts/TikTok style.
_MAX_CHUNK_WORDS = 7


def _chunks(narration: str) -> list[str]:
    """Split narration into short caption chunks, preferring clause/sentence boundaries."""
    pieces = [p.strip() for p in re.split(r"(?<=[.!?,;:।])\s+", narration) if p.strip()]
    out: list[str] = []
    for piece in pieces or [narration]:
        words = piece.split()
        if len(words) <= _MAX_CHUNK_WORDS:
            out.append(piece)
            continue
        for i in range(0, len(words), _MAX_CHUNK_WORDS):
            out.append(" ".join(words[i : i + _MAX_CHUNK_WORDS]))
    return out or [narration]


def scene_caption_lines(scene) -> list[tuple[str, float, float]]:
    """Timed caption lines RELATIVE to the scene start (0..scene.duration)."""
    chunks = _chunks(scene.narration)
    weights = [max(1, len(c)) for c in chunks]
    total_w = sum(weights)
    dur = max(0.5, float(scene.duration))
    lines: list[tuple[str, float, float]] = []
    t = 0.0
    for c, w in zip(chunks, weights):
        seg = dur * (w / total_w)
        lines.append((c, round(t, 2), round(min(dur, t + seg), 2)))
        t += seg
    return lines


def _ts(seconds: float) -> str:
    seconds = max(0.0, seconds)
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = int(seconds % 60)
    ms = int(round((seconds - int(seconds)) * 1000))
    if ms == 1000:  # rounding guard
        s, ms = s + 1, 0
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def write_srt(scenes, path: Path) -> Path:
    """Emit a standard .srt with absolute timings across the whole video."""
    path.parent.mkdir(parents=True, exist_ok=True)
    blocks: list[str] = []
    idx = 1
    for sc in scenes:
        for text, start, end in scene_caption_lines(sc):
            a = sc.start + start
            b = sc.start + end
            blocks.append(f"{idx}\n{_ts(a)} --> {_ts(b)}\n{text}\n")
            idx += 1
    path.write_text("\n".join(blocks) + "\n", encoding="utf-8")
    return path
