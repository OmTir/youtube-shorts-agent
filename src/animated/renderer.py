"""Step 10 — Final renderer.

Concatenate the composed per-scene clips into one continuous ``final_video.mp4`` at
1080x1920, re-encoded to uniform H.264 / AAC so the join is seamless regardless of any
tiny per-scene parameter drift. The music bed is added afterwards by music_engine.

Scene-to-scene transitions (xfade) are a Phase 2 refinement; Phase 1 does a clean cut concat.

Entry: ``merge(scenes, outdir, fps) -> Path``.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from . import config
from .progress import fail, progress


def merge(scenes, outdir: Path, fps: int | None = None) -> Path:
    progress("render", "Merging scenes", 88)
    rate = fps or config.FPS
    clips = [sc.final for sc in scenes if sc.final and Path(sc.final).exists()]
    if not clips:
        fail("No composed scenes to render.")

    listfile = outdir / "concat_scenes.txt"
    listfile.write_text(
        "".join(f"file '{Path(c).resolve().as_posix()}'\n" for c in clips),
        encoding="utf-8",
    )
    # Voice-only concat; music_engine adds the bed and writes the real final_video.mp4.
    out = outdir / "video_nomusic.mp4"
    cmd = [
        "ffmpeg",
        "-nostdin",
        "-loglevel",
        "error",
        "-y",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        str(listfile),
        "-r",
        str(rate),
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "21",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "160k",
        "-ar",
        "44100",
        "-movflags",
        "+faststart",
        str(out),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0 or not out.exists():
        fail(f"Final render failed: {proc.stderr[:300]}")
    return out
