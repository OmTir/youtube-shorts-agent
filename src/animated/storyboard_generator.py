"""Step 2 — Storyboard generation.

Assign each scene a camera move, an animation style, and a transition. Phase 1 uses a
deterministic mapping from the scene's emotion (with per-index variety so neighbouring
scenes never move identically) — fast, offline, and predictable. Phase 2 will swap in an
LLM-driven storyboard; the ``Scene`` fields it fills (camera / animation / transition) stay
the same, so ``animation_engine`` and ``renderer`` don't change.

Entry: ``storyboard(scenes, outdir) -> list[Scene]`` (also writes storyboard.json).
"""

from __future__ import annotations

import json
from pathlib import Path

from .models import Scene
from .progress import progress

# animation keys understood by animation_engine.build_scene_clip().
# Each tuple: (camera label, animation key, transition into this scene).
_BY_EMOTION: dict[str, list[tuple[str, str, str]]] = {
    "motivational": [
        ("slow zoom in", "ken_burns_in", "fade"),
        ("push in", "ken_burns_in", "slide_left"),
        ("rise", "tilt_up", "fade"),
    ],
    "serious": [
        ("slow zoom out", "ken_burns_out", "fade"),
        ("hold", "static", "fade"),
        ("settle down", "tilt_down", "fade"),
    ],
    "suspense": [
        ("pan right", "pan_right", "fade"),
        ("pan left", "pan_left", "fade"),
        ("creep in", "ken_burns_in", "fade"),
    ],
    "happy": [
        ("zoom in", "ken_burns_in", "slide_left"),
        ("pan right", "pan_right", "slide_left"),
        ("rise", "tilt_up", "slide_left"),
    ],
    "educational": [
        ("slow zoom in", "ken_burns_in", "fade"),
        ("pan right", "pan_right", "fade"),
        ("slow zoom out", "ken_burns_out", "fade"),
    ],
}


def storyboard(scenes: list[Scene], outdir: Path) -> list[Scene]:
    progress("storyboard", "Planning shots", 14)
    for idx, sc in enumerate(scenes):
        variants = _BY_EMOTION.get(sc.emotion, _BY_EMOTION["educational"])
        camera, animation, transition = variants[idx % len(variants)]
        sc.camera = camera
        sc.animation = animation
        sc.transition = (
            "none" if idx == 0 else transition
        )  # first scene has nothing to cut from

    (outdir / "storyboard.json").write_text(
        json.dumps(
            [
                {
                    "scene_id": s.scene_id,
                    "camera": s.camera,
                    "animation": s.animation,
                    "transition": s.transition,
                    "visual": s.visual,
                    "emotion": s.emotion,
                }
                for s in scenes
            ],
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    progress("storyboard", "Storyboard ready", 18)
    return scenes
