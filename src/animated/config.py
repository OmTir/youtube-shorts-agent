"""Environment-driven settings for the animated-video pipeline.

Follows the repo convention: constants read from ``os.environ`` at import with sane
defaults (no config class, no secrets in code). Override any of these via the shell or
the repo-root ``.env`` (loaded by ``make_short._load_env`` before this module is used).
"""

from __future__ import annotations

import os
from pathlib import Path

# Repo root: src/animated/config.py -> parents[2].
REPO = Path(__file__).resolve().parents[2]

# --- Output geometry (YouTube Shorts) ---
VIDEO_W = 1080
VIDEO_H = 1920
FPS = int(
    os.environ.get("ANIMATED_FPS", "30")
)  # 30 is M1-friendly; set 60 for smoother motion.

# --- Scene sizing ---
# Target seconds per scene before the real voiceover duration is known; the actual scene
# length is set from its synthesized narration, then clamped into this range.
SCENE_MIN = float(os.environ.get("ANIMATED_SCENE_MIN", "2.5"))
SCENE_MAX = float(os.environ.get("ANIMATED_SCENE_MAX", "8.0"))
WORDS_PER_SEC = float(os.environ.get("ANIMATED_WPS", "2.6"))  # speaking-rate estimate

# --- ComfyUI (optional local Stable Diffusion) ---
COMFYUI_HOST = os.environ.get("COMFYUI_HOST", "http://127.0.0.1:8188")
COMFYUI_MODEL = os.environ.get("COMFYUI_MODEL", "sd_xl_base_1.0.safetensors")
COMFYUI_STEPS = int(os.environ.get("COMFYUI_STEPS", "25"))
COMFYUI_CFG = float(os.environ.get("COMFYUI_CFG", "7.0"))
COMFYUI_SAMPLER = os.environ.get("COMFYUI_SAMPLER", "dpmpp_2m")
COMFYUI_SCHEDULER = os.environ.get("COMFYUI_SCHEDULER", "karras")
# SDXL-friendly portrait latent (2:3); upscaled/cropped to 1080x1920 during animation.
COMFYUI_W = int(os.environ.get("COMFYUI_W", "832"))
COMFYUI_H = int(os.environ.get("COMFYUI_H", "1216"))
COMFYUI_TIMEOUT = int(
    os.environ.get("COMFYUI_TIMEOUT", "600")
)  # seconds to wait per image
COMFYUI_NEGATIVE = os.environ.get(
    "COMFYUI_NEGATIVE",
    "blurry, low quality, low resolution, watermark, text, signature, deformed, "
    "extra limbs, disfigured, ugly, jpeg artifacts, oversaturated",
)

# --- Background music ---
# Drop royalty-free tracks into music/<emotion>/ (motivational, serious, suspense, happy,
# educational). Empty folders simply mean "no music bed" — the pipeline still renders.
MUSIC_DIR = Path(os.environ.get("ANIMATED_MUSIC_DIR", str(REPO / "music")))
MUSIC_VOLUME = float(
    os.environ.get("ANIMATED_MUSIC_VOLUME", "0.16")
)  # bed level before ducking

# --- Retry ---
RETRY_ATTEMPTS = int(os.environ.get("ANIMATED_RETRY", "2"))
