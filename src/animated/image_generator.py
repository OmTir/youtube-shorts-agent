"""Step 4 — Image generation.

Generate one still per scene. Preference order, degrading gracefully so a video ALWAYS
renders on a machine without a local Stable Diffusion stack:

    1. ComfyUI (SDXL) at COMFYUI_HOST — a standard txt2img workflow driven by the API.
    2. Pexels stock photo (if PEXELS_API_KEY is set) searched on the scene's visual.
    3. A generated vertical gradient still (always works, fully offline).

Images land in ``<outdir>/images/scene_XXX.png`` and are recorded on each Scene. Batch
generation with a per-image retry; ComfyUI reachability is probed once and cached.

Entry: ``generate_images(scenes, outdir) -> list[Scene]``.
"""

from __future__ import annotations

import functools
import json
import subprocess
import time
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

from . import config
from .models import Scene
from .progress import log, progress

# Vary the fallback gradient per scene so consecutive plain backgrounds never repeat.
_GRADIENTS = [
    ("0x0F2027", "0x2C5364"),
    ("0x1A2980", "0x26D0CE"),
    ("0x232526", "0x414345"),
    ("0x42275A", "0x734B6D"),
    ("0x0B486B", "0xF56217"),
    ("0x136A8A", "0x267871"),
    ("0x3A1C71", "0xD76D77"),
    ("0x000428", "0x004E92"),
]


@functools.lru_cache(maxsize=1)
def comfyui_available() -> bool:
    """Probe ComfyUI once. Cached so a fleet of scenes doesn't re-check a down server."""
    try:
        with urllib.request.urlopen(
            f"{config.COMFYUI_HOST}/system_stats", timeout=3
        ) as resp:
            return resp.status == 200
    except Exception:  # noqa: BLE001
        return False


def _workflow(prompt: str, seed: int) -> dict:
    """A minimal SDXL txt2img graph in ComfyUI's prompt-API format."""
    return {
        "3": {
            "class_type": "KSampler",
            "inputs": {
                "seed": seed,
                "steps": config.COMFYUI_STEPS,
                "cfg": config.COMFYUI_CFG,
                "sampler_name": config.COMFYUI_SAMPLER,
                "scheduler": config.COMFYUI_SCHEDULER,
                "denoise": 1.0,
                "model": ["4", 0],
                "positive": ["6", 0],
                "negative": ["7", 0],
                "latent_image": ["5", 0],
            },
        },
        "4": {
            "class_type": "CheckpointLoaderSimple",
            "inputs": {"ckpt_name": config.COMFYUI_MODEL},
        },
        "5": {
            "class_type": "EmptyLatentImage",
            "inputs": {
                "width": config.COMFYUI_W,
                "height": config.COMFYUI_H,
                "batch_size": 1,
            },
        },
        "6": {
            "class_type": "CLIPTextEncode",
            "inputs": {"text": prompt, "clip": ["4", 1]},
        },
        "7": {
            "class_type": "CLIPTextEncode",
            "inputs": {"text": config.COMFYUI_NEGATIVE, "clip": ["4", 1]},
        },
        "8": {
            "class_type": "VAEDecode",
            "inputs": {"samples": ["3", 0], "vae": ["4", 2]},
        },
        "9": {
            "class_type": "SaveImage",
            "inputs": {"filename_prefix": "animscene", "images": ["8", 0]},
        },
    }


def _http_json(url: str, payload: dict | None = None, timeout: int = 30) -> dict:
    data = json.dumps(payload).encode() if payload is not None else None
    headers = {"Content-Type": "application/json"} if payload is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read())


def _comfyui_generate(prompt: str, seed: int, dest: Path) -> bool:
    """Submit one txt2img job, poll history, download the first output image to `dest`."""
    client_id = uuid.uuid4().hex
    try:
        sub = _http_json(
            f"{config.COMFYUI_HOST}/prompt",
            {"prompt": _workflow(prompt, seed), "client_id": client_id},
        )
    except Exception as exc:  # noqa: BLE001
        log(f"ComfyUI submit failed: {exc}")
        return False
    prompt_id = sub.get("prompt_id")
    if not prompt_id:
        return False

    # Poll history until this prompt has produced outputs (or we time out) — ~1s per poll.
    image_ref = None
    for _ in range(max(1, config.COMFYUI_TIMEOUT)):
        try:
            hist = _http_json(f"{config.COMFYUI_HOST}/history/{prompt_id}", timeout=10)
        except Exception:  # noqa: BLE001
            hist = {}
        entry = hist.get(prompt_id)
        if entry:
            for node_out in (entry.get("outputs") or {}).values():
                images = node_out.get("images") or []
                if images:
                    image_ref = images[0]
                    break
        if image_ref:
            break
        time.sleep(1)

    if not image_ref:
        return False
    qs = urllib.parse.urlencode(
        {
            "filename": image_ref.get("filename", ""),
            "subfolder": image_ref.get("subfolder", ""),
            "type": image_ref.get("type", "output"),
        }
    )
    try:
        req = urllib.request.Request(f"{config.COMFYUI_HOST}/view?{qs}")
        with urllib.request.urlopen(req, timeout=60) as resp, open(dest, "wb") as f:
            f.write(resp.read())
    except Exception as exc:  # noqa: BLE001
        log(f"ComfyUI image fetch failed: {exc}")
        return False
    return dest.exists() and dest.stat().st_size > 1000


def _pexels_still(query: str, dest: Path) -> bool:
    """Fetch a single high-res portrait stock photo (reuses make_short's Pexels client)."""
    try:
        import make_short

        if not make_short.PEXELS_API_KEY or not make_short._is_english_query(query):
            return False
        data = make_short._pexels_get(
            "v1/search?per_page=8&orientation=portrait&query="
            + urllib.parse.quote(query)
        )
        for photo in data.get("photos") or []:
            src = photo.get("src", {})
            link = src.get("large2x") or src.get("original") or src.get("portrait")
            if not link:
                continue
            try:
                make_short._download(link, dest)
            except Exception:  # noqa: BLE001
                continue
            if dest.exists() and dest.stat().st_size > 1000:
                return True
    except Exception as exc:  # noqa: BLE001
        log(f"Pexels still failed: {exc}")
    return False


def _gradient_still(idx: int, dest: Path) -> None:
    c0, c1 = _GRADIENTS[idx % len(_GRADIENTS)]
    spec = (
        f"gradients=s={config.VIDEO_W}x{config.VIDEO_H}:c0={c0}:c1={c1}"
        f":x0=0:y0=0:x1={config.VIDEO_W}:y1={config.VIDEO_H}:type=linear:duration=1:rate=1"
    )
    proc = subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            spec,
            "-frames:v",
            "1",
            str(dest),
        ],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0 or not dest.exists():
        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-loglevel",
                "error",
                "-y",
                "-f",
                "lavfi",
                "-i",
                f"color=c={c0}:s={config.VIDEO_W}x{config.VIDEO_H}",
                "-frames:v",
                "1",
                str(dest),
            ],
            check=True,
        )


def generate_images(scenes: list[Scene], outdir: Path) -> list[Scene]:
    imgdir = outdir / "images"
    imgdir.mkdir(parents=True, exist_ok=True)
    use_comfy = comfyui_available()
    if use_comfy:
        log(f"ComfyUI reachable — generating AI images ({config.COMFYUI_MODEL}).")
    else:
        log("ComfyUI not reachable — using stock photo / gradient fallback.")

    n = len(scenes) or 1
    for idx, sc in enumerate(scenes):
        pct = 26 + int(18 * idx / n)
        progress("images", f"Image {sc.scene_id}/{len(scenes)}", pct)
        dest = imgdir / f"scene_{sc.scene_id:03d}.png"
        made = False

        if use_comfy:
            # Prepend the cartoon style so every scene renders in one consistent drawn look.
            styled = f"{config.COMFYUI_STYLE}{sc.prompt}"
            for attempt in range(config.RETRY_ATTEMPTS):
                if _comfyui_generate(styled, sc.scene_id * 1000 + 7 + attempt, dest):
                    made = True
                    break

        if not made and _pexels_still(sc.visual or sc.narration[:60], dest):
            made = True

        if not made:
            _gradient_still(idx, dest)

        sc.image = dest

    progress("images", "Images ready", 44)
    return scenes
