"""Step 9 — Scene composer.

Combine one scene's motion clip, its voiceover, and its burned captions into a finished,
self-contained ``scene_final_XXX.mp4`` (with audio). Uses the same cinematic grade + vignette
+ Pillow-PNG caption overlay approach as make_short.compose (this ffmpeg build has no libass).

Music is added later, once, over the whole concatenated video (see music_engine) for a single
cohesive bed rather than a per-scene restart.

Entry: ``compose_scene(scene, outdir, lang) -> Path``.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import captions_overlay as cap

from . import config
from .caption_generator import scene_caption_lines
from .progress import fail
from .models import Scene


def compose_scene(scene: Scene, outdir: Path, lang: str = "en") -> Path:
    cdir = outdir / "captions"
    cdir.mkdir(parents=True, exist_ok=True)
    dur = max(0.5, float(scene.duration))

    # Burned captions for THIS scene (timed within 0..dur), placed near the bottom.
    lines = scene_caption_lines(scene)
    overlays = list(
        cap.build_caption_overlays(
            lines, cdir, f"scene{scene.scene_id:03d}", lang, pos="bottom"
        )
    )

    dest = outdir / "videos" / "scenes" / f"scene_final_{scene.scene_id:03d}.mp4"
    dest.parent.mkdir(parents=True, exist_ok=True)

    cmd = [
        "ffmpeg",
        "-nostdin",
        "-loglevel",
        "error",
        "-y",
        "-i",
        str(scene.video),
        "-i",
        str(scene.voice),
    ]
    for ov in overlays:
        cmd += ["-loop", "1", "-i", str(cdir / ov.name)]

    # Cinematic grade + soft vignette; darkened just enough that white captions stay readable.
    fc = (
        f"[0:v]scale={config.VIDEO_W}:{config.VIDEO_H},setsar=1,"
        "eq=brightness=-0.05:contrast=1.07:saturation=1.18,vignette=PI/5[v0];"
    )
    prev = "v0"
    for idx, ov in enumerate(overlays, start=2):  # 0=video, 1=voice, 2..=caption pngs
        nxt = f"v{idx}"
        fc += (
            f"[{prev}][{idx}:v]overlay=0:{ov.y}:"
            f"enable='gte(t,{ov.start:.2f})*lt(t,{ov.end:.2f})'[{nxt}];"
        )
        prev = nxt
    fc = fc.rstrip(";")

    cmd += [
        "-filter_complex",
        fc,
        "-map",
        f"[{prev}]",
        "-map",
        "1:a",
        "-t",
        f"{dur:.3f}",
        "-r",
        str(config.FPS),
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "21",
        "-c:a",
        "aac",
        "-b:a",
        "160k",
        "-ar",
        "44100",
        "-movflags",
        "+faststart",
        str(dest),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0 or not dest.exists():
        fail(f"Scene {scene.scene_id} compose failed: {proc.stderr[:300]}")
    scene.final = dest
    return dest
