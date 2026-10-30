"""Environment-driven settings for the animated-video pipeline.

Follows the repo convention: constants read from ``os.environ`` at import with sane
defaults (no config class, no secrets in code). Override any of these via the shell or
the repo-root ``.env`` (loaded by ``make_short._load_env`` before this module is used).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

# Repo root: src/animated/config.py -> parents[2].
REPO = Path(__file__).resolve().parents[2]

# Shared brand kit (fonts/colours/pacing/audio) lives at the repo root — import it so the
# animated pipeline paces and sounds the same as the others.
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
import brand  # noqa: E402

# --- Output geometry (YouTube Shorts) ---
VIDEO_W = 1080
VIDEO_H = 1920
FPS = int(
    os.environ.get("ANIMATED_FPS", "30")
)  # 30 is M1-friendly; set 60 for smoother motion.

# --- Scene sizing ---
# Target seconds per scene before the real voiceover duration is known; the actual scene
# length is set from its synthesized narration, then clamped into this range. Defaults come
# from the shared brand kit (fast, consistent pacing) and can still be overridden per-env.
SCENE_MIN = float(os.environ.get("ANIMATED_SCENE_MIN", str(brand.SCENE_MIN)))
SCENE_MAX = float(os.environ.get("ANIMATED_SCENE_MAX", str(brand.SCENE_MAX)))
WORDS_PER_SEC = float(os.environ.get("ANIMATED_WPS", str(brand.WORDS_PER_SEC)))
MOTION_ZOOM = float(os.environ.get("ANIMATED_MOTION_ZOOM", str(brand.MOTION_ZOOM)))

# --- ComfyUI (optional local Stable Diffusion) ---
# Defaults tuned for an SD 1.5 cartoon/illustration checkpoint, which is what runs on an
# 8GB Apple-Silicon machine (SDXL needs ~12-16GB). Point COMFYUI_MODEL at any checkpoint in
# ComfyUI/models/checkpoints. For SDXL on a bigger machine, also bump COMFYUI_W/H to 832x1216.
COMFYUI_HOST = os.environ.get("COMFYUI_HOST", "http://127.0.0.1:8188")
COMFYUI_MODEL = os.environ.get("COMFYUI_MODEL", "dreamlike-anime-1.0.safetensors")
COMFYUI_STEPS = int(os.environ.get("COMFYUI_STEPS", "26"))
COMFYUI_CFG = float(os.environ.get("COMFYUI_CFG", "7.0"))
COMFYUI_SAMPLER = os.environ.get("COMFYUI_SAMPLER", "dpmpp_2m")
COMFYUI_SCHEDULER = os.environ.get("COMFYUI_SCHEDULER", "karras")
# SD1.5-friendly portrait latent (2:3); upscaled/cropped to 1080x1920 during animation.
COMFYUI_W = int(os.environ.get("COMFYUI_W", "512"))
COMFYUI_H = int(os.environ.get("COMFYUI_H", "768"))
COMFYUI_TIMEOUT = int(
    os.environ.get("COMFYUI_TIMEOUT", "600")
)  # seconds to wait per image
# A cartoon style nudge prepended to every image prompt (keeps the look consistent across
# scenes so a character reads as the same drawn style throughout).
COMFYUI_STYLE = os.environ.get(
    "COMFYUI_STYLE", "storybook cartoon illustration, cute, vibrant, clean lineart, "
)
# Push the illustration look and away from photoreal / malformed anatomy.
COMFYUI_NEGATIVE = os.environ.get(
    "COMFYUI_NEGATIVE",
    "photo, photograph, realistic, 3d render, blurry, low quality, low resolution, "
    "watermark, text, signature, deformed, extra limbs, disfigured, bad anatomy, ugly, "
    "jpeg artifacts, oversaturated",
)

# --- Background music ---
# Drop royalty-free tracks into music/<emotion>/ (motivational, serious, suspense, happy,
# educational). Empty folders simply mean "no music bed" — the pipeline still renders.
MUSIC_DIR = Path(os.environ.get("ANIMATED_MUSIC_DIR", str(brand.MUSIC_DIR)))
MUSIC_VOLUME = float(
    os.environ.get("ANIMATED_MUSIC_VOLUME", str(brand.MUSIC_VOLUME))
)  # bed level before ducking

# --- Retry ---
RETRY_ATTEMPTS = int(os.environ.get("ANIMATED_RETRY", "2"))
