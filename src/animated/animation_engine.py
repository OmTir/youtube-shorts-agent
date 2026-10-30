"""Step 6 — Motion animation engine.

Turn a static still into a moving 1080x1920 scene clip using ffmpeg's ``zoompan`` filter
(the same proven approach as make_short's Ken Burns B-roll). The storyboard's ``animation``
key selects the move. Phase 1 ships the core moves; richer effects (rotation, camera shake,
motion blur, parallax, particle overlays) are Phase 2/3 and fall back to Ken Burns here.

Entry: ``build_scene_clip(scene, outdir, fps) -> Path`` writing ``videos/scenes/scene_XXX.mp4``.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from . import config
from .progress import log

# Centered crop window expressions for zoompan.
_CX = "iw/2-(iw/zoom/2)"
_CY = "ih/2-(ih/zoom/2)"


def _zoompan(animation: str, frames: int) -> str:
    """Build the zoompan sub-filter expression for a given animation over `frames` frames."""
    f = max(1, frames)
    denom = max(1, f - 1)
    zmax = config.MOTION_ZOOM  # shared brand pacing (snappier Ken Burns)
    rate = (zmax - 1.0) / f  # per-frame zoom step for Ken Burns

    if animation == "ken_burns_out":
        z = f"max({zmax:.4f}-{rate:.6f}*on,1.0)"
        x, y = _CX, _CY
    elif animation == "pan_right":
        z = "1.12"
        x, y = f"(iw-iw/zoom)*on/{denom}", _CY
    elif animation == "pan_left":
        z = "1.12"
        x, y = f"(iw-iw/zoom)*(1-on/{denom})", _CY
    elif animation == "tilt_up":
        z = "1.12"
        x, y = _CX, f"(ih-ih/zoom)*(1-on/{denom})"
    elif animation == "tilt_down":
        z = "1.12"
        x, y = _CX, f"(ih-ih/zoom)*on/{denom}"
    elif animation == "static":
        z = "1.02"
        x, y = _CX, _CY
    else:  # ken_burns_in (default)
        z = f"min(zoom+{rate:.6f},{zmax:.4f})"
        x, y = _CX, _CY

    return (
        f"zoompan=z='{z}':x='{x}':y='{y}':d={f}:"
        f"s={config.VIDEO_W}x{config.VIDEO_H}:fps={config.FPS}"
    )


def build_scene_clip(scene, outdir: Path, fps: int | None = None) -> Path:
    """Render one still into a silent motion clip matching the scene's voiceover duration."""
    if fps:
        config.FPS = fps  # allow the CLI --fps to override at runtime
    vdir = outdir / "videos" / "scenes"
    vdir.mkdir(parents=True, exist_ok=True)
    dest = vdir / f"scene_{scene.scene_id:03d}.mp4"

    dur = max(0.5, float(scene.duration))
    frames = int(round(dur * config.FPS))

    # Pre-scale the still to fill 1080x1920 (so zoompan always has pixels), then animate.
    pre = (
        f"scale={config.VIDEO_W}:{config.VIDEO_H}:force_original_aspect_ratio=increase,"
        f"crop={config.VIDEO_W}:{config.VIDEO_H},setsar=1"
    )
    vf = f"{pre},{_zoompan(scene.animation, frames)},setsar=1"

    cmd = [
        "ffmpeg",
        "-nostdin",
        "-loglevel",
        "error",
        "-y",
        "-loop",
        "1",
        "-i",
        str(scene.image),
        "-t",
        f"{dur:.3f}",
        "-vf",
        vf,
        "-r",
        str(config.FPS),
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-pix_fmt",
        "yuv420p",
        str(dest),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0 or not dest.exists():
        # Fallback: a plain static clip (no motion) so a broken zoompan never kills the render.
        log(
            f"Motion failed for scene {scene.scene_id} ({proc.stderr[:160]}); using static."
        )
        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-loglevel",
                "error",
                "-y",
                "-loop",
                "1",
                "-i",
                str(scene.image),
                "-t",
                f"{dur:.3f}",
                "-vf",
                pre,
                "-r",
                str(config.FPS),
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-pix_fmt",
                "yuv420p",
                str(dest),
            ],
            check=True,
        )
    scene.video = dest
    return dest
