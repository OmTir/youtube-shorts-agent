#!/usr/bin/env python3
"""Generate an ORIGINAL faceless Short (great for the Business / SaaS / AI niche) from a topic.

Pipeline (all local, all open-source — no copyrighted source footage):

    script (Ollama) -> voiceover (Piper TTS, else macOS `say`) -> caption timing (Whisper)
    -> background (Pexels B-roll if PEXELS_API_KEY set, else animated gradient)
    -> compose 9:16 (colored headline + captions + voiceover) -> ready-to-post mp4 + caption.txt

Usage:
    python make_short.py --topic "3 AI tools every founder should use" --out output
    python make_short.py --niche "SaaS"         # auto-pick a topic in the niche

Emits newline-delimited JSON progress (same protocol as pipeline_web.py).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

import captions_overlay as cap
import pipeline_db
from pipeline_web import finalize_hashtags


def _load_env() -> None:
    """Minimal .env loader (no dependency). Reads repo-root .env, then .env.example as fallback."""
    root = Path(__file__).resolve().parent
    for name in (".env", ".env.example"):
        f = root / name
        if not f.exists():
            continue
        for line in f.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            os.environ.setdefault(key.strip(), val.strip())


_load_env()

OLLAMA_HOST = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434")
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "llama3.2:3b")
# Translation (script mode) benefits from a stronger multilingual model; opt in via env, e.g.
# OLLAMA_TRANSLATE_MODEL=qwen3:8b for better Hindi grammar (slower on low-RAM machines).
TRANSLATE_MODEL = os.environ.get("OLLAMA_TRANSLATE_MODEL", OLLAMA_MODEL)
WHISPER_MODEL = os.environ.get("WHISPER_MODEL", "tiny")
PEXELS_API_KEY = os.environ.get("PEXELS_API_KEY", "")
PIPER_BIN = str(Path(sys.executable).parent / "piper")
KOKORO_ONNX = os.environ.get("KOKORO_ONNX", "models/kokoro/kokoro-v1.0.onnx")
KOKORO_VOICES = os.environ.get("KOKORO_VOICES", "models/kokoro/voices-v1.0.bin")
REPO = Path(__file__).resolve().parent


def _p(rel: str) -> Path:
    """Resolve a model path relative to the repo root (so cwd doesn't matter)."""
    p = Path(rel)
    return p if p.is_absolute() else REPO / p


# Voice per language. engine: kokoro (most natural) -> piper -> macOS `say`, with graceful fallback.
VOICES = {
    "en": {"engine": "kokoro", "kokoro_voice": "af_heart", "kokoro_lang": "en-us",
           "piper": "models/piper/en_US-lessac-medium.onnx"},
    "hi": {"engine": "kokoro", "kokoro_voice": "hf_alpha", "kokoro_lang": "hi", "say": "Lekha"},
    "ar": {"engine": "piper", "piper": "models/piper/ar_JO-kareem-medium.onnx", "say": "Majed"},
}
LANG_NAMES = {"en": "English", "hi": "Hindi", "ar": "Arabic"}
_KOKORO = None  # cached model

_RECORDER: "pipeline_db.Recorder | None" = None


def emit(obj: dict) -> None:
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()
    if _RECORDER is not None:
        _RECORDER.handle(obj)


def fail(message: str):
    emit({"type": "error", "message": message})
    sys.exit(1)


# --------------------------------------------------------------------------- #
# Stage 1 — script (local LLM, structured JSON)
# --------------------------------------------------------------------------- #
SCRIPT_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "script": {"type": "array", "items": {"type": "string"}},
        "description": {"type": "string"},
        "hashtags": {"type": "array", "items": {"type": "string"}},
        "broll_queries": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["title", "script", "hashtags", "broll_queries"],
}

SCRIPT_PROMPT = """You are a scriptwriter for faceless short-form videos in the Business / SaaS / AI niche.
Write a punchy spoken script for a 30-45 second vertical Short about: {topic}

Write the title and EVERY script sentence in {language}.
{script_rules}
The "script" field MUST be an array of 6 to 8 spoken sentences (90-120 words total), in order:
1) a scroll-stopping hook,
2-6) concrete, valuable points (tips, facts, steps) — conversational, specific, no fluff,
last) a short call to action.
Each sentence 10-20 words, plain text to be read aloud. NO emojis, NO bullet symbols, NO numbering.
{extra}
Also provide:
- title: catchy, max 8 words, in {language} (same script rules as above).
- description: one line, in {language}.
- hashtags: 6-8 lowercase tags, no '#'.
- broll_queries: 4 short visual search terms — ALWAYS IN ENGLISH (they are stock-footage search
  terms) — for MODERN, visually striking, cinematic scenes (well-lit, dynamic, beautiful),
  e.g. "city skyline timelapse", "neon server room", "slow motion coffee pour".

Return JSON only with keys: title, script, description, hashtags, broll_queries.
Topic: {topic}
"""

# Per-language purity rules. Small models code-switch into English/other languages, which the
# native-language TTS voice then mispronounces. These force a single, TTS-readable script.
SCRIPT_RULES = {
    "hi": (
        "CRITICAL LANGUAGE RULES: Write the title and the ENTIRE script ONLY in pure Hindi in "
        "Devanagari script. Do NOT use any Roman/Latin letters (a-z, A-Z) or English words anywhere. "
        "Write technical terms in Devanagari (AI -> 'ए.आई.', startup -> 'स्टार्टअप', SaaS -> 'सास', "
        "cloud -> 'क्लाउड', data -> 'डेटा'). Write EVERY number as Hindi words "
        "(2026 -> 'दो हज़ार छब्बीस', 3 -> 'तीन'). Never use words from any other language."
    ),
    "ar": (
        "CRITICAL LANGUAGE RULES: Write the title and the ENTIRE script ONLY in pure Arabic script. "
        "Do NOT use any Roman/Latin letters or English words anywhere. Transliterate technical terms "
        "into Arabic letters, and write every number as Arabic words. Never use other languages."
    ),
}


def _ollama_generate(prompt: str, schema: dict, temperature: float, model: str | None = None) -> dict | None:
    """Call Ollama and parse its JSON response. Returns None on any failure (never exits) so
    optional callers (e.g. b-roll keywords) can fall back gracefully."""
    mdl = model or OLLAMA_MODEL
    options = {"temperature": temperature}
    if os.environ.get("OLLAMA_CPU") == "1":  # GPU works on macOS 26+; set this only to force CPU
        options["num_gpu"] = 0
    body = json.dumps(
        {
            "model": mdl,
            "prompt": prompt,
            "stream": False,
            "format": schema,
            "options": options,
            **({"think": False} if mdl.startswith("qwen3") else {}),
        }
    ).encode()
    req = urllib.request.Request(
        f"{OLLAMA_HOST}/api/generate", data=body, headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(req, timeout=1800) as resp:
            data = json.loads(resp.read())
    except Exception:  # noqa: BLE001
        return None
    if data.get("error"):
        return None
    text = re.sub(r"<think>.*?</think>", "", data.get("response", ""), flags=re.DOTALL)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, re.DOTALL)
        if m:
            try:
                return json.loads(m.group(0))
            except json.JSONDecodeError:
                pass
    return None


def ollama_json(prompt: str, schema: dict, temperature: float = 0.6, model: str | None = None) -> dict:
    out = _ollama_generate(prompt, schema, temperature, model=model)
    if out is None:
        fail(f"Could not get a usable response from Ollama at {OLLAMA_HOST}. Is `ollama serve` running?")
    return out  # type: ignore[return-value]


def _ollama_free() -> None:
    """Ask Ollama to unload its models from memory (keep_alive=0). Called once scripting is done so
    the voiceover (Kokoro) and ffmpeg stages have RAM — important on low-memory (8GB) machines."""
    for mdl in {OLLAMA_MODEL, TRANSLATE_MODEL}:
        try:
            body = json.dumps({"model": mdl, "keep_alive": 0}).encode()
            req = urllib.request.Request(
                f"{OLLAMA_HOST}/api/generate", data=body, headers={"Content-Type": "application/json"}
            )
            urllib.request.urlopen(req, timeout=10).read()
        except Exception:  # noqa: BLE001
            pass


def pick_topic(niche: str) -> str:
    emit({"type": "progress", "stage": "script", "label": f"Choosing a {niche} topic", "pct": 4})
    out = ollama_json(
        f'Give ONE specific, engaging short-video topic in the "{niche}" niche. '
        'Return JSON: {{"topic": "<short phrase>"}}'.replace("{{", "{").replace("}}", "}"),
        {"type": "object", "properties": {"topic": {"type": "string"}}, "required": ["topic"]},
    )
    return (out.get("topic") or f"{niche} tips").strip()


def _narration_from(data: dict) -> str:
    script = data.get("script")
    if isinstance(script, list):
        return " ".join(str(s).strip() for s in script if str(s).strip())
    return str(data.get("script") or data.get("narration") or "").strip()


def _latin_impurity(text: str) -> int:
    """Count Latin letters + ASCII digits — for non-Latin languages these are foreign tokens
    (e.g. 'AI', 'Startup', '2026') the native TTS voice mispronounces."""
    return sum(1 for ch in text if ("a" <= ch <= "z") or ("A" <= ch <= "Z") or ch.isdigit())


# Stubborn English tokens the small model leaks even after retries — mapped to TTS-readable
# Devanagari so the Hindi voice and burned-in captions both stay correct.
_HI_TOKENS = {
    "ai": "ए.आई.", "api": "ए.पी.आई.", "saas": "सास", "ceo": "सी.ई.ओ.", "cto": "सी.टी.ओ.",
    "seo": "एस.ई.ओ.", "roi": "आर.ओ.आई.", "kpi": "के.पी.आई.", "b2b": "बी.टू.बी.",
    "url": "यू.आर.एल.", "app": "ऐप", "apps": "ऐप्स", "startup": "स्टार्टअप",
    "cloud": "क्लाउड", "data": "डेटा", "tools": "टूल्स", "tool": "टूल",
}
_HI_DIGITS = {"0": "शून्य", "1": "एक", "2": "दो", "3": "तीन", "4": "चार",
              "5": "पाँच", "6": "छह", "7": "सात", "8": "आठ", "9": "नौ"}


def _sanitize_native(text: str, lang: str) -> str:
    """Final deterministic pass: replace any residual Latin tokens/digits with Devanagari so the
    text is fully readable by the Hindi TTS voice. Known tech terms are transliterated; unknown
    Latin words are left as-is (rare after the regeneration retries)."""
    if lang != "hi" or not text:
        return text
    text = re.sub(r"[A-Za-z]+", lambda m: _HI_TOKENS.get(m.group(0).lower(), m.group(0)), text)
    text = re.sub(r"\d", lambda m: " " + _HI_DIGITS[m.group(0)] + " ", text)
    return re.sub(r"\s+", " ", text).strip()


def write_script(topic: str, lang: str = "en") -> dict:
    emit({"type": "progress", "stage": "script", "label": "Writing script", "pct": 8})
    language = LANG_NAMES.get(lang, "English")
    rules = SCRIPT_RULES.get(lang, "")
    # Hybrid: English uses the fast default model; non-English uses the (stronger) translate model
    # for better native grammar — only matters when OLLAMA_TRANSLATE_MODEL differs from OLLAMA_MODEL.
    gen_model = TRANSLATE_MODEL if lang != "en" else None
    data = ollama_json(
        SCRIPT_PROMPT.format(topic=topic, language=language, script_rules=rules, extra=""),
        SCRIPT_SCHEMA,
        temperature=0.6,
        model=gen_model,
    )
    narration = _narration_from(data)

    # The small model sometimes writes too little; nudge once for a fuller script.
    if len(narration.split()) < 40:
        emit({"type": "progress", "stage": "script", "label": "Expanding script", "pct": 12})
        data = ollama_json(
            SCRIPT_PROMPT.format(
                topic=topic,
                language=language,
                script_rules=rules,
                extra="IMPORTANT: write the FULL 6-8 sentences (90-120 words). Do not stop after one line.",
            ),
            SCRIPT_SCHEMA,
            temperature=0.7,
            model=gen_model,
        )
        narration = _narration_from(data) or narration

    # For non-Latin languages, small models leak English/foreign tokens ("AI", "2026", "Zukunft")
    # that the native TTS voice mispronounces. Detect the leak and regenerate (stricter) up to twice.
    if rules:
        for attempt in range(2):
            if _latin_impurity(narration) <= 4:
                break
            emit({"type": "progress", "stage": "script",
                  "label": f"Rewriting in pure {language}", "pct": 12 + attempt})
            data = ollama_json(
                SCRIPT_PROMPT.format(
                    topic=topic,
                    language=language,
                    script_rules=rules,
                    extra=f"Your previous draft used English letters or digits. REWRITE entirely in "
                          f"{language} native script ONLY — zero Latin letters, spell all numbers as words.",
                ),
                SCRIPT_SCHEMA,
                temperature=0.5,
                model=gen_model,
            )
            narration = _narration_from(data) or narration

    if not narration:
        fail("Script had no narration.")
    data["title"] = (data.get("title") or topic).strip()[:80]
    sc = data.get("script")
    if isinstance(sc, list) and sc:
        data["script_lines"] = [str(s).strip() for s in sc if str(s).strip()]
    else:
        data["script_lines"] = [p.strip() for p in re.split(r"(?<=[.!?।])\s+", narration) if p.strip()]

    # Deterministic native-script cleanup so the TTS voice and captions read identical, clean text.
    if lang in SCRIPT_RULES:
        data["title"] = _sanitize_native(data["title"], lang)
        data["script_lines"] = [_sanitize_native(s, lang) for s in data["script_lines"]]
        if data.get("description"):
            data["description"] = _sanitize_native(data["description"], lang)
        narration = " ".join(data["script_lines"])

    data["narration"] = narration
    if not (data.get("description") or "").strip():
        data["description"] = data["title"]
    emit(
        {
            "type": "progress",
            "stage": "script",
            "label": f"Script ready ({len(narration.split())} words): {data['title']}",
            "pct": 18,
        }
    )
    return data


_LISTING_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "description": {"type": "string"},
        "hashtags": {"type": "array", "items": {"type": "string"}},
        "broll_queries": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["title", "description", "hashtags", "broll_queries"],
}


def derive_listing(narration: str, lang: str) -> dict:
    """One best-effort call for the whole listing: a catchy title + one-line description + hashtags
    (all in the target language) plus 4 English b-roll keywords. Folding these into a single call
    keeps the per-video LLM work small (important on low-RAM machines). Returns {} on failure.
    Non-English uses the (better-multilingual) translation model, so a Hindi run stays on ONE model."""
    language = LANG_NAMES.get(lang, "English")
    model = TRANSLATE_MODEL if lang in SCRIPT_RULES else OLLAMA_MODEL
    prompt = (
        f"For this short video script return JSON with: a CATCHY YouTube Short title (max 8 words, "
        f"in {language}); a single-line description (in {language}); 6-8 lowercase hashtags (no '#'); "
        f"and 4 short ENGLISH b-roll search terms for modern, cinematic stock footage. "
        f"{SCRIPT_RULES.get(lang, '')} "
        'Return JSON {"title":"...","description":"...","hashtags":[...],"broll_queries":[...]} only.'
        "\n\nScript:\n" + narration[:1200]
    )
    out = _ollama_generate(prompt, _LISTING_SCHEMA, 0.5, model=model)
    return out or {}


def _script_lang(text: str) -> str:
    """Roughly detect the script's own language by alphabet, so we can translate when it does
    not match the voice the user selected."""
    deva = sum(1 for ch in text if "ऀ" <= ch <= "ॿ")
    arab = sum(1 for ch in text if "؀" <= ch <= "ۿ")
    latin = sum(1 for ch in text if "a" <= ch.lower() <= "z")
    if deva and deva >= latin:
        return "hi"
    if arab and arab >= latin:
        return "ar"
    return "en"


def translate_lines(lines: list[str], target_lang: str) -> list[str]:
    """Translate each line into the target language (native script), preserving meaning and the
    one-line-per-line structure. Falls back to the originals if the model is unavailable."""
    language = LANG_NAMES.get(target_lang, "English")
    schema = {
        "type": "object",
        "properties": {"lines": {"type": "array", "items": {"type": "string"}}},
        "required": ["lines"],
    }
    numbered = "\n".join(f"{i + 1}. {ln}" for i, ln in enumerate(lines))
    prompt = (
        f"Translate each numbered line below into natural, fluent {language} for a spoken video. "
        f"{SCRIPT_RULES.get(target_lang, '')} Return the SAME number of lines, same order, meaning "
        f'preserved. Return JSON {{"lines": ["...", "..."]}} only.\n\n{numbered}'
    )
    out = _ollama_generate(prompt, schema, 0.3, model=TRANSLATE_MODEL)
    got = [str(s).strip() for s in (out or {}).get("lines", []) if str(s).strip()] if out else []
    return got if len(got) == len(lines) else (got or lines)


def build_script(text: str, title: str, broll: list[str], lang: str) -> dict:
    """Turn a user-supplied script into a video. The script is used verbatim when it is already in
    the selected language; otherwise it is translated into that language first (so a Hindi voice
    never has to read English text). B-roll keywords are derived if the caller gave none."""
    emit({"type": "progress", "stage": "script", "label": "Preparing your script", "pct": 8})
    lines: list[str] = []
    for block in re.split(r"[\r\n]+", text):
        block = block.strip()
        if not block:
            continue
        lines.extend(p.strip() for p in re.split(r"(?<=[.!?।])\s+", block) if p.strip())
    if not lines:
        fail("The provided script is empty.")

    title = title.strip()
    # If the script is not in the chosen language, translate it (and the title) before voicing.
    if _script_lang(" ".join(lines)) != lang:
        emit({"type": "progress", "stage": "script",
              "label": f"Translating to {LANG_NAMES.get(lang, lang)}", "pct": 12})
        lines = translate_lines(lines, lang)
        if title and _script_lang(title) != lang:
            title = (translate_lines([title], lang) or [title])[0]

    data: dict = {"script_lines": lines}
    if lang in SCRIPT_RULES:  # same Devanagari/native cleanup as the generated path
        data["script_lines"] = [_sanitize_native(s, lang) for s in data["script_lines"]]
    narration = " ".join(data["script_lines"])
    data["narration"] = narration

    # ONE call for the whole listing: catchy title + description + hashtags + b-roll keywords
    # (best-effort; the user's own title always wins if they provided one).
    emit({"type": "progress", "stage": "script", "label": "Writing title, tags & b-roll", "pct": 14})
    meta = derive_listing(narration, lang)
    data["title"] = (title or str(meta.get("title") or "").strip() or lines[0]).strip()[:80]
    data["description"] = str(meta.get("description") or "").strip() or data["title"]
    data["hashtags"] = [str(t) for t in (meta.get("hashtags") or [])]
    if lang in SCRIPT_RULES:
        data["title"] = _sanitize_native(data["title"], lang)
        data["description"] = _sanitize_native(data["description"], lang)

    queries = [q for q in broll if q and _is_english_query(q)]
    if not queries:
        queries = [str(q).strip() for q in (meta.get("broll_queries") or [])
                   if _is_english_query(str(q).strip())]
    data["broll_queries"] = queries  # may be empty -> fetch_broll uses English defaults

    emit(
        {
            "type": "progress",
            "stage": "script",
            "label": f"Script ready ({len(narration.split())} words): {data['title']}",
            "pct": 18,
        }
    )
    return data


# --------------------------------------------------------------------------- #
# Stage 2 — voiceover
# --------------------------------------------------------------------------- #
# Mastering chain: remove rumble, gentle compression for fullness, normalize loudness for social.
_MASTER_AF = (
    "highpass=f=80,"
    "acompressor=threshold=-18dB:ratio=3:attack=5:release=120,"
    "loudnorm=I=-16:TP=-1.5:LRA=11"
)


def _master(src: Path, dst: Path) -> None:
    proc = subprocess.run(
        ["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-i", str(src),
         "-af", _MASTER_AF, "-ar", "44100", "-ac", "1", str(dst)],
        capture_output=True, text=True,
    )
    if proc.returncode != 0 or not dst.exists():
        subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-i", str(src), str(dst)], check=True)


def _kokoro_synth(text: str, voice_name: str, raw: Path, lang: str = "en-us") -> bool:
    global _KOKORO
    import soundfile as sf
    from kokoro_onnx import Kokoro

    if _KOKORO is None:
        _KOKORO = Kokoro(str(_p(KOKORO_ONNX)), str(_p(KOKORO_VOICES)))
    samples, sr = _KOKORO.create(text, voice=voice_name, speed=1.0, lang=lang)
    sf.write(str(raw), samples, sr)
    return raw.exists()


def synth_voice(narration: str, out_wav: Path, lang: str = "en") -> None:
    emit({"type": "progress", "stage": "voiceover", "label": "Synthesizing voiceover", "pct": 24})
    voice = VOICES.get(lang, VOICES["en"])
    raw = out_wav.with_name("voice_raw.wav")
    done = False

    if voice.get("engine") == "kokoro" and _p(KOKORO_ONNX).exists():
        try:
            done = _kokoro_synth(
                narration, voice.get("kokoro_voice", "af_heart"), raw, voice.get("kokoro_lang", "en-us")
            )
        except Exception as exc:  # noqa: BLE001
            emit({"type": "log", "message": f"Kokoro failed ({exc}) — falling back."})

    piper_model = voice.get("piper")
    if not done and piper_model and _p(piper_model).exists() and Path(PIPER_BIN).exists():
        proc = subprocess.run(
            [PIPER_BIN, "-m", str(_p(piper_model)), "-f", str(raw)],
            input=narration, capture_output=True, text=True,
        )
        done = proc.returncode == 0 and raw.exists()

    if not done:  # macOS `say` (also the path for Hindi)
        say_cmd = ["say"] + (["-v", voice["say"]] if voice.get("say") else [])
        aiff = raw.with_suffix(".aiff")
        subprocess.run(say_cmd + ["-o", str(aiff), narration], check=True)
        subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-i", str(aiff), str(raw)], check=True)
        aiff.unlink(missing_ok=True)

    _master(raw, out_wav)               # polish: fuller, louder, consistent
    raw.unlink(missing_ok=True)


def audio_duration(path: Path) -> float:
    proc = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=nokey=1:noprint_wrappers=1", str(path)],
        capture_output=True, text=True,
    )
    try:
        return float(proc.stdout.strip())
    except ValueError:
        return 0.0


# --------------------------------------------------------------------------- #
# Stage 3 — caption timing (Whisper on our own clean voiceover)
# --------------------------------------------------------------------------- #
def caption_lines(sentences: list[str], total: float) -> list[tuple[str, float, float]]:
    """Caption from the KNOWN script text (correct in any language), timed proportionally to
    each sentence's length. Avoids re-transcribing the TTS (which garbles non-English)."""
    emit({"type": "progress", "stage": "captions", "label": "Timing captions", "pct": 44})
    sentences = [s.strip() for s in sentences if s and s.strip()]
    if not sentences:
        return []
    weights = [max(1, len(s)) for s in sentences]
    total_w = sum(weights)
    lines: list[tuple[str, float, float]] = []
    t = 0.0
    for s, w in zip(sentences, weights):
        seg = total * (w / total_w)
        lines.append((s, round(t, 2), round(min(total, t + seg), 2)))
        t += seg
    emit({"type": "progress", "stage": "captions", "label": "Captions ready", "pct": 52})
    return lines


# --------------------------------------------------------------------------- #
# Stage 4 — background (Pexels B-roll if key, else animated gradient)
# --------------------------------------------------------------------------- #
GRADIENT_FALLBACK = "color=c=0x0f2027:s=1080x1920"


def gen_gradient(dur: float, out: Path) -> None:
    spec = (
        f"gradients=s=1080x1920:c0=0x0F2027:c1=0x203A43:c2=0x2C5364:"
        f"x0=0:y0=0:x1=1080:y1=1920:type=linear:speed=0.012:duration={dur:.2f}:rate=30"
    )
    proc = subprocess.run(
        ["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-f", "lavfi", "-i", spec,
         "-t", f"{dur:.2f}", str(out)],
        capture_output=True, text=True,
    )
    if proc.returncode != 0 or not out.exists():
        subprocess.run(
            ["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-f", "lavfi",
             "-i", f"{GRADIENT_FALLBACK}:d={dur:.2f}", "-t", f"{dur:.2f}", str(out)],
            check=True,
        )


_UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko)"
_REFRAME = "crop=ih*9/16:ih,scale=1080:1920,setsar=1"

# Bias each query toward modern, beautiful footage; vary the look per clip so the
# background never repeats. Each query is tried enriched first, then bare as a fallback.
_AESTHETIC = ["cinematic", "aesthetic slow motion", "4k bokeh", "modern minimal", "cinematic aerial"]


def _q_variants(q: str, idx: int) -> list[str]:
    """Enriched (prettier) query first, then the plain query so we never come back empty."""
    return [f"{q} {_AESTHETIC[idx % len(_AESTHETIC)]}", q]


def _is_english_query(q: str) -> bool:
    """Pexels only searches well in English. For non-English videos the model sometimes writes
    b-roll queries in the native script (e.g. Hindi), which returns zero results — drop those."""
    has_latin = any("a" <= c.lower() <= "z" for c in q)
    has_nonlatin = any(c.isalpha() and not ("a" <= c.lower() <= "z") for c in q)
    return has_latin and not has_nonlatin


def _pexels_get(path_qs: str) -> dict:
    req = urllib.request.Request(
        "https://api.pexels.com/" + path_qs,
        headers={"Authorization": PEXELS_API_KEY, "User-Agent": _UA},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read())


def _download(url: str, dest: Path) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": _UA})
    with urllib.request.urlopen(req, timeout=90) as resp, open(dest, "wb") as f:
        shutil.copyfileobj(resp, f)


def _valid_clip(path: Path) -> bool:
    """True only if `path` is a real, playable video (a partial/corrupt download is not)."""
    if not path.exists() or path.stat().st_size < 10_000:
        return False
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0",
         "-show_entries", "stream=codec_type", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True,
    )
    return r.returncode == 0 and "video" in r.stdout


def _broll_video(q: str, per: float, dest: Path) -> bool:
    # Larger HD pool, portrait-first: more choice + crisper footage = a more modern look.
    data = _pexels_get("videos/search?per_page=8&orientation=portrait&size=large&query=" + urllib.parse.quote(q))
    # Prefer genuinely vertical clips (tall source crops cleaner to 9:16 than a landscape pan).
    vids = sorted(
        data.get("videos") or [],
        key=lambda v: (v.get("height", 0) < v.get("width", 1)),  # portrait clips first
    )
    for vid in vids:
        mp4s = [vf for vf in vid.get("video_files", []) if vf.get("file_type") == "video/mp4" and vf.get("height")]
        mp4s.sort(key=lambda vf: vf["height"])
        # Smallest file that is still full-HD-tall — sharp at 1080x1920 without a huge download.
        pick = next((vf for vf in mp4s if vf["height"] >= 1280), mp4s[-1] if mp4s else None)
        if not pick:
            continue
        raw = dest.with_suffix(".src.mp4")
        try:
            _download(pick["link"], raw)
        except Exception:  # noqa: BLE001
            raw.unlink(missing_ok=True)
            continue
        proc = subprocess.run(
            ["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-i", str(raw), "-t", f"{per:.2f}",
             "-vf", _REFRAME, "-an", "-r", "30", "-c:v", "libx264", "-preset", "veryfast",
             "-pix_fmt", "yuv420p", str(dest)],
            capture_output=True, text=True,
        )
        raw.unlink(missing_ok=True)
        if proc.returncode == 0 and _valid_clip(dest):
            return True
        dest.unlink(missing_ok=True)  # drop a corrupt/partial encode
    return False


def _broll_photo(q: str, per: float, dest: Path) -> bool:
    data = _pexels_get("v1/search?per_page=8&orientation=portrait&query=" + urllib.parse.quote(q))
    for photo in data.get("photos") or []:
        src = photo.get("src", {})
        # High-res source first so the slow zoom stays crisp (portrait is only 800x1200).
        link = src.get("large2x") or src.get("original") or src.get("portrait")
        if not link:
            continue
        raw = dest.with_suffix(".src.jpg")
        try:
            _download(link, raw)
        except Exception:  # noqa: BLE001
            raw.unlink(missing_ok=True)
            continue
        frames = max(1, int(per * 30))
        # Ken Burns slow zoom on a still photo.
        vf = (
            "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,"
            f"zoompan=z='min(zoom+0.0010,1.18)':d={frames}:s=1080x1920:fps=30,setsar=1"
        )
        proc = subprocess.run(
            ["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-loop", "1", "-i", str(raw),
             "-t", f"{per:.2f}", "-vf", vf, "-r", "30", "-c:v", "libx264", "-preset", "veryfast",
             "-pix_fmt", "yuv420p", str(dest)],
            capture_output=True, text=True,
        )
        raw.unlink(missing_ok=True)
        if proc.returncode == 0 and _valid_clip(dest):
            return True
        dest.unlink(missing_ok=True)  # drop a corrupt/partial encode
    return False


def fetch_broll(queries: list[str], dur: float, outdir: Path) -> Path | None:
    if not PEXELS_API_KEY:
        return None
    queries = [q.strip() for q in queries if q and _is_english_query(q.strip())][:5] or [
        "business technology office", "city skyline night", "data center servers",
    ]
    per = max(3.0, dur / len(queries))
    prepared: list[Path] = []
    for i, q in enumerate(queries):
        dest = outdir / f"bclip_{i}.mp4"
        want_video = i % 3 != 2  # ~2 of every 3 clips are motion video (more modern than stills)
        ok = False
        for variant in _q_variants(q, i):  # pretty query first, plain query as fallback
            try:
                if want_video:
                    ok = _broll_video(variant, per, dest) or _broll_photo(variant, per, dest)
                else:
                    ok = _broll_photo(variant, per, dest) or _broll_video(variant, per, dest)
            except Exception as exc:  # noqa: BLE001
                emit({"type": "log", "message": f"B-roll '{variant}' skipped: {exc}"})
            if ok and _valid_clip(dest):
                break
        if ok and _valid_clip(dest):
            prepared.append(dest)
        else:
            dest.unlink(missing_ok=True)
    if not prepared:
        emit({"type": "log", "message": "No usable B-roll fetched — using gradient background."})
        return None

    # Loop the prepared clips until they cover the full narration; concat (re-encoded for safety).
    seq, total = [], 0.0
    while total < dur:
        for p in prepared:
            seq.append(p)
            total += per
            if total >= dur:
                break
    listfile = outdir / "broll_list.txt"
    listfile.write_text("".join(f"file '{p.name}'\n" for p in seq), encoding="utf-8")
    bg = outdir / "bg.mp4"
    subprocess.run(
        ["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0",
         "-i", listfile.name, "-t", f"{dur:.2f}", "-r", "30", "-c:v", "libx264",
         "-preset", "veryfast", "-pix_fmt", "yuv420p", bg.name],
        cwd=str(outdir), capture_output=True, text=True,
    )
    return bg if _valid_clip(bg) else None


def make_background(dur: float, queries: list[str], outdir: Path) -> Path:
    emit({"type": "progress", "stage": "visuals", "label": "Building background", "pct": 60})
    bg = fetch_broll(queries, dur, outdir)
    if bg:
        emit({"type": "log", "message": "Using Pexels B-roll background."})
        return bg
    if PEXELS_API_KEY:
        emit({"type": "log", "message": "No B-roll found — using gradient background."})
    else:
        emit({"type": "log", "message": "No PEXELS_API_KEY — using gradient background."})
    bg = outdir / "bg.mp4"
    gen_gradient(dur, bg)
    return bg


# --------------------------------------------------------------------------- #
# Stage 5 — compose
# --------------------------------------------------------------------------- #
def compose(bg: Path, wav: Path, title: str, lines, dur: float, outdir: Path, lang: str = "en") -> Path:
    emit({"type": "progress", "stage": "render", "label": "Composing the short", "pct": 78})
    # Captions burned at the BOTTOM of the screen (single placement, synced to the voiceover).
    overlays = list(cap.build_caption_overlays(lines, outdir, "short", lang, pos="bottom"))

    out = outdir / "short.mp4"
    cmd = ["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-i", bg.name, "-i", wav.name]
    for ov in overlays:
        cmd += ["-loop", "1", "-i", ov.name]

    # Cinematic grade: richer color + a soft vignette for depth, and darkened enough that
    # white captions stay readable and "pop" over the footage.
    fc = "[0:v]scale=1080:1920,setsar=1,eq=brightness=-0.05:contrast=1.07:saturation=1.20,vignette=PI/5[v0];"
    prev = "v0"
    for idx, ov in enumerate(overlays, start=2):  # inputs: 0=bg, 1=audio, 2..=png overlays
        nxt = f"v{idx}"
        # Exclusive end (lt) so neighbouring captions never overlap at the shared boundary frame.
        fc += (
            f"[{prev}][{idx}:v]overlay=0:{ov.y}:"
            f"enable='gte(t,{ov.start:.2f})*lt(t,{ov.end:.2f})'[{nxt}];"
        )
        prev = nxt
    fc = fc.rstrip(";")

    cmd += [
        "-filter_complex", fc, "-map", f"[{prev}]", "-map", "1:a",
        "-t", f"{dur:.2f}",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
        "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart",
        out.name,
    ]
    proc = subprocess.run(cmd, cwd=str(outdir), capture_output=True, text=True)
    if proc.returncode != 0 or not out.exists():
        fail(f"Compose failed: {proc.stderr[:300]}")
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description="Generate an original faceless Short from a topic.")
    ap.add_argument("--topic", default="", help="exact topic; if omitted, one is auto-picked for --niche")
    ap.add_argument("--niche", default="Business/SaaS/AI")
    ap.add_argument("--lang", default="en", choices=["en", "hi", "ar"], help="voiceover/script/caption language")
    ap.add_argument("--script", default="", help="use this exact script verbatim (skips LLM scripting)")
    ap.add_argument("--script-file", default="", help="read the verbatim script from this file")
    ap.add_argument("--title", default="", help="optional title when using --script (else first line)")
    ap.add_argument("--broll", default="", help="optional comma-separated English b-roll keywords")
    ap.add_argument("--out", default="output")
    ap.add_argument("--source", default="cli", choices=["cli", "web"])
    args = ap.parse_args()

    job = f"short-{uuid.uuid4().hex[:8]}"
    outdir = Path(args.out) / job
    outdir.mkdir(parents=True, exist_ok=True)
    emit({"type": "job", "id": job})

    # A verbatim script (inline or from a file) switches off LLM scripting.
    script_text = args.script.strip()
    if not script_text and args.script_file:
        script_text = Path(args.script_file).read_text(encoding="utf-8").strip()

    topic = args.topic.strip() or (args.title.strip() if script_text else "") or "(auto)"
    global _RECORDER
    _RECORDER = pipeline_db.Recorder(
        job_key=job, url=f"topic:{topic}", max_clips=1, source=args.source, model=OLLAMA_MODEL
    )

    try:
        if script_text:
            broll = [q.strip() for q in args.broll.split(",") if q.strip()]
            script = build_script(script_text, args.title, broll, args.lang)
            topic = script["title"]
        else:
            if not args.topic.strip():
                topic = pick_topic(args.niche)
            script = write_script(topic, args.lang)
        _RECORDER.set_video(topic, None)

        # Persist the exact spoken/caption text so the script (e.g. Hindi grammar) is reviewable.
        emit(
            {
                "type": "transcript",
                "index": 1,
                "lang": args.lang,
                "title": script.get("title"),
                "narration": script.get("narration"),
                "lines": script.get("script_lines"),
            }
        )

        _ollama_free()  # free LLM RAM before the memory-heavy voiceover + ffmpeg stages

        wav = outdir / "voice.wav"
        synth_voice(script["narration"], wav, args.lang)
        dur = audio_duration(wav)
        if dur <= 0:
            fail("Voiceover produced no audio.")

        lines = caption_lines(script["script_lines"], dur)
        bg = make_background(dur, script.get("broll_queries") or [], outdir)
        short = compose(bg, wav, script["title"], lines, dur, outdir, args.lang)

        tags = finalize_hashtags([str(t) for t in (script.get("hashtags") or [])])
        # Ready-to-post caption file (title, optional description, hashtags).
        desc = (script.get("description") or "").strip()
        parts = [script["title"]]
        if desc and desc != script["title"]:
            parts.append(desc)
        parts.append(" ".join(tags))
        (outdir / "caption.txt").write_text("\n\n".join(parts) + "\n", encoding="utf-8")
        emit(
            {
                "type": "clip",
                "index": 1,
                "title": script["title"],
                "description": desc,
                "file": short.name,
                "url": f"/api/clips/{outdir.name}/{short.name}",
                "duration": round(dur, 1),
                "hashtags": tags,
            }
        )
        emit({"type": "done", "count": 1})
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001
        fail(f"{type(exc).__name__}: {exc}")
    finally:
        if _RECORDER:
            _RECORDER.close()


if __name__ == "__main__":
    main()
