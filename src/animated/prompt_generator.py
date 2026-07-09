"""Step 3 — Image-prompt generation.

For every scene, craft a high-quality text-to-image prompt suitable for SDXL / FLUX /
ComfyUI, following the template:

    Subject + Environment + Lighting + Mood + Style + Composition + Quality

One batched Ollama call produces all prompts (cheaper on low-RAM machines than N calls).
If the LLM is unavailable, a deterministic template is assembled from the scene's visual
description and emotion, so image generation is never blocked. Prompts are written to
``<outdir>/prompts/scene_XXX.txt`` and stored on each Scene.

Entry: ``generate_prompts(scenes, outdir) -> list[Scene]``.
"""

from __future__ import annotations

from pathlib import Path

from .models import Scene
from .progress import log, progress

_SCHEMA = {
    "type": "object",
    "properties": {
        "prompts": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "scene_id": {"type": "integer"},
                    "prompt": {"type": "string"},
                },
                "required": ["scene_id", "prompt"],
            },
        }
    },
    "required": ["prompts"],
}

_PROMPT = """You write text-to-image prompts for a Stable Diffusion XL model.
For each scene below, write ONE vivid prompt using this exact structure, comma-separated:

Subject, Environment, Lighting, Mood, Style, Composition, Quality

Rules:
- Cinematic, modern, visually striking. Vertical 9:16 framing.
- Always end with quality tags: "vertical composition, ultra detailed, 4k, cinematic".
- No text, letters, logos, or watermarks in the image.
- Match the scene's emotion in lighting and mood.

Scenes:
{scenes}

Return JSON: {{"prompts": [{{"scene_id": 1, "prompt": "..."}}]}}
"""

# Emotion -> (lighting, mood, style) fragments for the deterministic fallback.
_MOOD = {
    "motivational": (
        "golden hour rim lighting",
        "uplifting, aspirational",
        "cinematic, epic",
    ),
    "serious": (
        "soft low-key lighting",
        "somber, thoughtful",
        "cinematic, muted color grade",
    ),
    "suspense": (
        "dramatic chiaroscuro lighting",
        "tense, mysterious",
        "cinematic, moody, teal and orange",
    ),
    "happy": ("bright natural lighting", "cheerful, vibrant", "cinematic, colorful"),
    "educational": (
        "clean even lighting",
        "clear, informative",
        "modern, minimal, cinematic",
    ),
}
_QUALITY = "vertical composition, ultra detailed, 4k, cinematic"


def _fallback_prompt(sc: Scene) -> str:
    subject = sc.visual or sc.narration[:60]
    lighting, mood, style = _MOOD.get(sc.emotion, _MOOD["educational"])
    return f"{subject}, modern environment, {lighting}, {mood} mood, {style} style, {_QUALITY}"


def generate_prompts(scenes: list[Scene], outdir: Path) -> list[Scene]:
    progress("prompts", "Writing image prompts", 20)
    pdir = outdir / "prompts"
    pdir.mkdir(parents=True, exist_ok=True)

    by_id: dict[int, str] = {}
    try:
        import make_short

        scene_lines = "\n".join(
            f"{s.scene_id}. emotion={s.emotion}; show: {s.visual or s.narration[:80]}"
            for s in scenes
        )
        out = make_short._ollama_generate(
            _PROMPT.format(scenes=scene_lines), _SCHEMA, temperature=0.5
        )
        for item in (out or {}).get("prompts") or []:
            try:
                by_id[int(item["scene_id"])] = str(item.get("prompt") or "").strip()
            except (KeyError, ValueError, TypeError):
                continue
    except Exception as exc:  # noqa: BLE001
        log(f"Prompt LLM unavailable ({exc}); using template prompts.")

    for sc in scenes:
        sc.prompt = by_id.get(sc.scene_id) or _fallback_prompt(sc)
        (pdir / f"scene_{sc.scene_id:03d}.txt").write_text(
            sc.prompt + "\n", encoding="utf-8"
        )

    progress("prompts", f"{len(scenes)} prompts ready", 24)
    return scenes
