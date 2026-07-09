"""Shared data structures passed between animated-video stages.

One small dataclass carries a scene from analysis all the way to the final render; each
stage fills in the fields it owns (analysis -> emotion/duration, storyboard -> camera/…,
prompt -> prompt, image -> image, animation -> video, voice -> voice, compose -> final).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path

# The five emotions the music engine maps to music/<emotion>/ folders. The scene analyzer
# is constrained to this set so downstream mapping never misses.
EMOTIONS = ("motivational", "serious", "suspense", "happy", "educational")


def normalize_emotion(value: str | None) -> str:
    """Coerce a free-text emotion label onto the supported set (defaults to 'educational')."""
    v = (value or "").strip().lower()
    if v in EMOTIONS:
        return v
    aliases = {
        "inspirational": "motivational",
        "inspiring": "motivational",
        "hopeful": "motivational",
        "energetic": "happy",
        "upbeat": "happy",
        "joyful": "happy",
        "excited": "happy",
        "tense": "suspense",
        "dramatic": "suspense",
        "mysterious": "suspense",
        "fear": "suspense",
        "sad": "serious",
        "somber": "serious",
        "calm": "serious",
        "neutral": "educational",
        "informative": "educational",
        "explainer": "educational",
    }
    return aliases.get(v, "educational")


@dataclass
class Scene:
    """One logical beat of the video — a chunk of narration and how to visualise it."""

    scene_id: int
    narration: str
    duration: float  # seconds; set from the synthesized voiceover
    emotion: str = "educational"
    visual: str = ""  # what to show (from scene analysis)

    # storyboard (how the shot moves)
    camera: str = "slow zoom in"
    animation: str = "ken_burns_in"
    transition: str = "fade"

    # image-prompt / generation
    prompt: str = ""
    image: Path | None = None  # still frame (generated or fallback)

    # media artifacts
    voice: Path | None = None  # per-scene voiceover wav
    video: Path | None = None  # motion clip (silent)
    final: Path | None = None  # composed clip (motion + voice + captions)

    start: float = 0.0  # absolute start on the final timeline

    def to_json(self) -> dict:
        d = asdict(self)
        for k in ("image", "voice", "video", "final"):
            d[k] = str(d[k]) if d[k] is not None else None
        return d


@dataclass
class VideoResult:
    """What the orchestrator hands back once the render is done."""

    title: str
    description: str
    hashtags: list[str] = field(default_factory=list)
    path: Path | None = None
    duration: float = 0.0
    scenes: list[Scene] = field(default_factory=list)
