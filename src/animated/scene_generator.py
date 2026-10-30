"""Step 1 — Transcript analysis.

Read ``transcript.txt`` and split it into logical scenes. Each scene keeps its narration
*verbatim* (so the voiceover and captions read the real words), plus an emotional tone and
a short visual requirement inferred by the local LLM. Duration is computed deterministically
from the narration's length (words / speaking-rate), clamped to a sensible per-scene range —
the exact length is finalised later from the synthesized voiceover.

Entry: ``generate_scenes(transcript, outdir, lang) -> list[Scene]`` (also writes scenes.json).
Falls back to a sentence-grouping heuristic when Ollama is unavailable, so it never blocks.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from . import config
from .models import EMOTIONS, Scene, normalize_emotion
from .progress import log, progress

_SCENES_SCHEMA = {
    "type": "object",
    "properties": {
        "scenes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "narration": {"type": "string"},
                    "emotion": {"type": "string"},
                    "visual": {"type": "string"},
                },
                "required": ["narration", "emotion", "visual"],
            },
        }
    },
    "required": ["scenes"],
}

_PROMPT = """You are a video director segmenting a transcript into scenes for a short vertical video.

Split the transcript below into {lo}-{hi} sequential scenes. Rules:
- Keep each scene's narration VERBATIM from the transcript — do NOT paraphrase, add, or drop words.
- Together, the scenes' narration must cover the ENTIRE transcript in order, with no gaps or overlaps.
- Each scene should be one coherent idea (roughly one to three sentences).
- For each scene also give:
  - "emotion": exactly one of: {emotions}
  - "visual": a short (<=12 words) description of what to SHOW on screen for this scene.

Return JSON: {{"scenes": [{{"narration": "...", "emotion": "...", "visual": "..."}}]}}

Transcript:
{transcript}
"""


def _read_transcript(transcript: str | Path) -> str:
    """Accept a path or raw text; return cleaned transcript text (markdown + stage
    directions stripped, so labels like ``[0:00 | Hook]`` are never voiced/captioned)."""
    text = ""
    if isinstance(transcript, Path):
        text = transcript.read_text(encoding="utf-8")
    else:
        p = Path(transcript)
        if len(transcript) < 400 and p.exists():
            text = p.read_text(encoding="utf-8")
        else:
            text = transcript
    try:
        import make_short

        text = make_short._clean_script_markup(text)
    except Exception:  # noqa: BLE001 — cleaning is best-effort; never block on it
        pass
    return re.sub(r"[ \t]+", " ", text).strip()


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?।])\s+", text) if s.strip()]


def _duration_for(narration: str) -> float:
    words = max(1, len(narration.split()))
    secs = words / max(0.5, config.WORDS_PER_SEC)
    return round(min(config.SCENE_MAX, max(config.SCENE_MIN, secs)), 2)


def _heuristic_scenes(text: str) -> list[dict]:
    """LLM-free fallback: group sentences into ~scene-sized chunks by word budget."""
    budget = int(config.SCENE_MAX * config.WORDS_PER_SEC)  # words that fit one scene
    scenes: list[dict] = []
    cur: list[str] = []
    cur_words = 0
    for sent in _sentences(text) or [text]:
        n = len(sent.split())
        if cur and cur_words + n > budget:
            scenes.append({"narration": " ".join(cur)})
            cur, cur_words = [], 0
        cur.append(sent)
        cur_words += n
    if cur:
        scenes.append({"narration": " ".join(cur)})
    return scenes


def generate_scenes(
    transcript: str | Path, outdir: Path, lang: str = "en"
) -> list[Scene]:
    progress("scenes", "Analyzing transcript", 4)
    text = _read_transcript(transcript)
    if not text:
        return []

    total_words = len(text.split())
    lo = max(2, min(4, total_words // 60))
    hi = max(lo + 1, min(12, total_words // 25))

    raw: list[dict] = []
    try:
        import make_short  # reuse the proven Ollama client (lazy import — heavy chain)

        out = make_short._ollama_generate(
            _PROMPT.format(
                lo=lo, hi=hi, emotions=", ".join(EMOTIONS), transcript=text[:6000]
            ),
            _SCENES_SCHEMA,
            temperature=0.3,
        )
        raw = (out or {}).get("scenes") or []
    except Exception as exc:  # noqa: BLE001
        log(f"Scene LLM unavailable ({exc}); using heuristic split.")

    # Coverage guard: small models often return one short scene and silently drop the rest of
    # the transcript. If the scenes don't cover most of the source words, fall back to the
    # heuristic split, which is guaranteed verbatim and complete.
    covered = sum(len(str(it.get("narration") or "").split()) for it in raw)
    if raw and covered < 0.7 * total_words:
        log(
            f"Scene LLM covered only {covered}/{total_words} words — using full-coverage split."
        )
        raw = []

    if not raw:
        log("Scene analysis fell back to sentence grouping.")
        raw = _heuristic_scenes(text)

    scenes: list[Scene] = []
    start = 0.0
    for i, item in enumerate(raw, start=1):
        narration = str(item.get("narration") or "").strip()
        if not narration:
            continue
        dur = _duration_for(narration)
        scenes.append(
            Scene(
                scene_id=i,
                narration=narration,
                duration=dur,
                emotion=normalize_emotion(item.get("emotion")),
                visual=str(item.get("visual") or "").strip(),
                start=round(start, 2),
            )
        )
        start += dur

    # Re-number in case blanks were skipped.
    for i, sc in enumerate(scenes, start=1):
        sc.scene_id = i

    # Step-1 output in the documented shape (storyboard/media fields are filled later).
    (outdir / "scenes.json").write_text(
        json.dumps(
            [
                {
                    "scene_id": s.scene_id,
                    "narration": s.narration,
                    "duration": s.duration,
                    "emotion": s.emotion,
                    "visual": s.visual,
                }
                for s in scenes
            ],
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    progress("scenes", f"{len(scenes)} scenes identified", 10)
    return scenes
