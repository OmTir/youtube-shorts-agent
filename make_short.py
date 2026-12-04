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
import math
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
import audio_branding
import brand
import copy_style
import fact_gate
import thumbnail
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
        "thumb_text": {"type": "string"},
        "broll_queries": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["title", "script", "hashtags", "broll_queries"],
}

SCRIPT_PROMPT = """You are a scriptwriter for faceless short-form videos about <<CHANNEL_NICHE>>.
Write a punchy spoken script for a TIGHT ~20-24 second vertical Short (never over 26s) about: {topic}
{facts}
Write the title and EVERY script sentence in {language}.
{script_rules}
The "script" field MUST be an array of 4 to 5 spoken sentences (54-62 words total) that
follow this retention structure, IN ORDER:
1) HOOK (0-3s): <<HOOK_GUIDANCE>>
2) PAYOFF (3-11s): pay off the hook IMMEDIATELY with the single most concrete fact — NO slow
   build-up, and NO "but here's what most people don't know" tease that never delivers. If there is
   a twist, STATE it rather than promising it. TIE IT TO THE VIEWER'S MONEY.
3) DETAIL (11-18s): one more concrete specific that deepens the payoff — a second item, a rival
   brand's version, a date, or who it affects. Still a statement, never a tease.
4) ENDING (18-24s): an easy, opinion-based QUESTION that makes people COMMENT (e.g. "Would you shop
   there? Comment below." / "Costco or Walmart — which wins?"). Prefer a real question over a generic CTA.
Do NOT add a subscribe line — the video ends on the question.
EVERY SENTENCE MUST CARRY A NEW FACT. A longer script is only allowed because there is MORE to
say, never because sentences are padded. No sentence may merely promise, tease, or set up
information that a later sentence delivers. If you cannot fill the length with real facts from
the material above, write FEWER sentences rather than padding.
BANNED ANYWHERE IN THE SCRIPT, not just the opening: "did you know", "the answer might surprise
you", "you won't believe", "let's dive into", "let's take a look", "here's what most people don't
know", "stay tuned", "the truth is", "the answer may shock you", "keep watching". A sentence
containing any of these is a failed sentence — replace it with a concrete fact.
THE LAST SENTENCE MUST BE A QUESTION addressed to the viewer. This is not optional: a script that
ends on a statement is wrong, however good the facts are. Count it as one of your sentences.
<<CHANNEL_NAME>>'s SIGNATURE ANGLE: every script must connect the news to an ordinary American's wallet — what
it could cost or save THEM. Keep it tight — every sentence 11-15 words, fast-paced, plain text
to be read aloud. NO emojis, NO bullet symbols, NO numbering.
{extra}
Also provide (title, description and thumb_text in {language}; hashtags and broll_queries in English):
- title: <<TITLE_GUIDANCE>>
- description: <<DESCRIPTION_GUIDANCE>>
- hashtags: <<HASHTAG_GUIDANCE>>
- thumb_text: <<THUMB_TEXT_GUIDANCE>>
- broll_queries: 4 short visual search terms — ALWAYS IN ENGLISH (they are stock-footage search
  terms) — that literally DEPICT THIS SCRIPT'S subject (not generic filler). Be specific and
  unambiguous: avoid bare words like "money" or "city". Name the country/context when it matters —
  for a U.S. topic use American imagery (e.g. "US dollar bills counting", "american supermarket
  aisle", "wall street trading floor"). Modern, well-lit, cinematic.

Return JSON only with keys: title, script, description, hashtags, thumb_text, broll_queries.
Topic: {topic}
""".replace("<<CHANNEL_NICHE>>", brand.CHANNEL_NICHE).replace(
    "<<CHANNEL_NAME>>", brand.CHANNEL_NAME or "This channel"
).replace(
    "<<HOOK_GUIDANCE>>", brand.HOOK_GUIDANCE
).replace(
    "<<TITLE_GUIDANCE>>", copy_style.TITLE_GUIDANCE
).replace("<<DESCRIPTION_GUIDANCE>>", copy_style.DESCRIPTION_GUIDANCE).replace(
    "<<HASHTAG_GUIDANCE>>", copy_style.HASHTAG_GUIDANCE
).replace("<<THUMB_TEXT_GUIDANCE>>", copy_style.THUMB_TEXT_GUIDANCE)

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


# No spoken branded outro. It used to close every Trending short with a subscribe ask, which
# turned out to be dead weight: average view duration is a few seconds on ~22s videos, so an ask
# at ~18s reaches almost nobody.
# Worse, it cost ~3.3s of runtime, lowering the completion percentage that actually ranks a Short.
# Ending on the script's own comment-question is both shorter and the stronger engagement signal.
# There is no spoken branded INTRO either — the hook must own the first ~3 seconds.
TRENDING_OUTRO = ""


# Spoken-word budget for the script BODY, sized to land the whole voiceover near 21-24s.
# Measured, not assumed: 59-65 spoken words run 20.7-23.7s (2.67-2.85 words/sec), so ~54 body
# words plus a ~9-word closing question lands in that band.
# An earlier retune cut this to 26 words (~13s) on the theory that shorter clips complete more
# often. In practice the best-performing Shorts were all 21-24s, so the budget matches what
# actually wins. Applied to BOTH the generated and verbatim --script paths.
SCRIPT_WORD_BUDGET = int(os.environ.get("BRAND_SCRIPT_WORD_BUDGET", "50"))


def _ensure_question_last(lines: list[str]) -> list[str]:
    """Move the script's question to the end so the video closes on the comment prompt.

    The prompt demands a question as the final sentence and the local model keeps stranding it in
    the middle, ending instead on a flat statement — which is how a Short gets views and zero
    comments. When a question exists somewhere, relocating it is lossless and deterministic; when
    none exists there is nothing to invent, so the script is returned untouched.
    """
    lines = [s for s in lines if s and s.strip()]
    if len(lines) < 2 or lines[-1].rstrip().endswith("?"):
        return lines
    for i in range(len(lines) - 2, -1, -1):
        if lines[i].rstrip().endswith("?"):
            moved = lines[i]
            return [*lines[:i], *lines[i + 1:], moved]
    return lines


def _cap_body_words(lines: list[str], budget: int = 48) -> list[str]:
    """Trim the script body to ~budget words, always keeping the LAST line (the ending question).

    Keeps whole opening sentences until the budget is hit, then appends the ending — so the Short
    stays ~25-30s even when the model overshoots. A no-op when the body is already within budget.
    """
    lines = [s for s in lines if s and s.strip()]
    if len(lines) <= 1:
        return lines
    ending = lines[-1]
    kept: list[str] = []
    used = 0
    for s in lines[:-1]:
        w = len(s.split())
        if kept and used + w > budget:
            break
        kept.append(s)
        used += w
    kept.append(ending)
    return kept


def _facts_block(headlines: list[str]) -> str:
    """Format current news headlines as a grounding block for the script prompt (empty if none)."""
    heads = [h.strip() for h in headlines if h and h.strip()][:8]
    if not heads:
        return ""
    return (
        "\nCURRENT FACTS — recent U.S. news headlines about this topic. Base the script ONLY on "
        "facts supported by these headlines; do NOT invent statistics, dates, dollar amounts, or "
        "quotes that aren't here. Ignore any headline unrelated to the topic:\n"
        + "\n".join(f"- {h}" for h in heads)
        + "\n"
    )


def _spoken_lines(data: dict) -> list[str]:
    """Every narrated line of a generated script — the text the fact gate scrutinises."""
    sc = data.get("script")
    if isinstance(sc, list) and sc:
        return [str(s).strip() for s in sc if str(s).strip()]
    return [p for p in re.split(r"(?<=[.!?])\s+", _narration_from(data).strip()) if p]


def write_script(
    topic: str, lang: str = "en", intro: str = "", outro: str = "", hook: str = "",
    facts: str = "", broll: str = ""
) -> dict:
    emit({"type": "progress", "stage": "script", "label": "Writing script", "pct": 8})
    language = LANG_NAMES.get(lang, "English")
    rules = SCRIPT_RULES.get(lang, "")
    # A custom hook (if given) replaces the HOOK beat and OPENS the video — the scroll-stopping line
    # must own the first ~3 seconds. Any branded outro is appended AFTER the script's own ending, so
    # it never touches the opening. Either way, always end on a comment-driving question.
    if hook:
        extra = (
            "Do NOT write your own HOOK — a custom opening hook is supplied as the first line. Start "
            "from the CURIOSITY beat, and END with an easy, opinion-based QUESTION that drives comments."
        )
    else:
        extra = (
            "Open with the strongest possible HOOK in the very first sentence, and END with an easy, "
            "opinion-based QUESTION that makes viewers comment (e.g. 'Would you...? Comment below.')."
        )
    # Hybrid: English uses the fast default model; non-English uses the (stronger) translate model
    # for better native grammar — only matters when OLLAMA_TRANSLATE_MODEL differs from OLLAMA_MODEL.
    gen_model = TRANSLATE_MODEL if lang != "en" else None
    data = ollama_json(
        SCRIPT_PROMPT.format(
            topic=topic, language=language, script_rules=rules, extra=extra, facts=facts
        ),
        SCRIPT_SCHEMA,
        temperature=0.6,
        model=gen_model,
    )
    narration = _narration_from(data)

    # The small model sometimes writes too little; nudge once for a fuller script.
    if len(narration.split()) < 24:
        emit({"type": "progress", "stage": "script", "label": "Expanding script", "pct": 12})
        data = ollama_json(
            SCRIPT_PROMPT.format(
                topic=topic,
                language=language,
                script_rules=rules,
                extra="IMPORTANT: write the FULL 4-5 sentences (54-62 words), ending on a question.",
                facts=facts,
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
                    facts=facts,
                ),
                SCRIPT_SCHEMA,
                temperature=0.5,
                model=gen_model,
            )
            narration = _narration_from(data) or narration

    # Factual gate. Pushed to open with a concrete specific, this model invents one — it produced
    # "Avis is quietly adding a $10 daily fee" and "Shell is quietly raising its fuel prices" from
    # headlines naming neither. Four promptings each moved the failure instead of removing it, so
    # the output is checked and regenerated against the specific complaint. English only; see
    # fact_gate.check().
    if lang == "en":
        for attempt in range(fact_gate.ATTEMPTS):
            report = fact_gate.check(_spoken_lines(data), data.get("title", ""), facts, topic)
            if report.ok:
                break
            emit({"type": "log", "message": f"Fact gate: {report.summary()} — rewriting."})
            emit({"type": "progress", "stage": "script",
                  "label": "Checking claims against sources", "pct": 13 + attempt})
            final_try = attempt == fact_gate.ATTEMPTS - 1
            data = ollama_json(
                SCRIPT_PROMPT.format(
                    topic=topic,
                    language=language,
                    script_rules=rules,
                    # The last attempt stops negotiating and bans specifics outright: a plainer
                    # true hook beats a punchier invented one.
                    extra=fact_gate.NO_SPECIFICS_PROMPT if final_try else report.correction_prompt(),
                    facts=facts,
                ),
                SCRIPT_SCHEMA,
                temperature=0.4,
                model=gen_model,
            )
            narration = _narration_from(data) or narration
        else:
            report = fact_gate.check(_spoken_lines(data), data.get("title", ""), facts, topic)
            if not report.ok and fact_gate.STRICT:
                fail(
                    f"Script kept asserting claims the sources do not support ({report.summary()}). "
                    "Refusing to render — publishing a false claim about a real business is worse "
                    "than shipping nothing. Try a topic with better news coverage, or set "
                    "FACT_GATE_STRICT=0 to render it anyway and review by hand."
                )
            if not report.ok:
                emit({"type": "log", "message":
                      f"WARNING — unsourced claims left in: {report.summary()}. Review before publishing."})

    if not narration:
        fail("Script had no narration.")
    data["title"] = (data.get("title") or topic).strip()[:80]
    sc = data.get("script")
    if isinstance(sc, list) and sc:
        data["script_lines"] = [str(s).strip() for s in sc if str(s).strip()]
    else:
        data["script_lines"] = [p.strip() for p in re.split(r"(?<=[.!?।])\s+", narration) if p.strip()]

    # Hard length cap: the small model overshoots the word limit. Keep the opening sentences up to a
    # word budget, ALWAYS preserving the last line (the comment-question ending). At ~2.7 words/sec
    # a 26-word budget lands the voiceover near 12-15s — chosen because average view duration was
    # 4.9s, so completion percentage (not length) is what a Short is ranked on.
    data["script_lines"] = _ensure_question_last(data["script_lines"])
    data["script_lines"] = _cap_body_words(data["script_lines"], budget=SCRIPT_WORD_BUDGET)
    for key in ("title", "description", "thumb_text"):
        if isinstance(data.get(key), str):
            data[key] = _strip_stray_escapes(data[key])

    # Deterministic native-script cleanup so the TTS voice and captions read identical, clean text.
    if lang in SCRIPT_RULES:
        data["title"] = _sanitize_native(data["title"], lang)
        data["script_lines"] = [_sanitize_native(s, lang) for s in data["script_lines"]]
        if data.get("description"):
            data["description"] = _sanitize_native(data["description"], lang)
        if data.get("thumb_text"):
            data["thumb_text"] = _sanitize_native(data["thumb_text"], lang)
        narration = " ".join(data["script_lines"])

    # HOOK FIRST: a custom hook opens the video (owns the first ~3s). A branded outro (Trending) is
    # appended AFTER the script's own comment-question ending. (intro is unused now — kept for API
    # compatibility; there is no spoken branded intro.)
    lead = [s.strip() for s in (intro, hook) if s.strip()]
    if lead:
        data["script_lines"] = [*lead, *data["script_lines"]]
    if outro.strip():
        data["script_lines"] = [*data["script_lines"], outro.strip()]
    if lead or outro.strip():
        narration = " ".join(data["script_lines"])

    data["narration"] = narration
    if not (data.get("description") or "").strip():
        data["description"] = data["title"]
    data["thumb_text"] = (data.get("thumb_text") or "").strip() or copy_style.thumb_text_from_title(
        data["title"]
    )
    # Prefer caller-supplied b-roll keywords (topic-relevant footage); else the model's picks.
    # Then qualify country-ambiguous terms (e.g. "money") so the b-roll matches the script's context.
    supplied = [q.strip() for q in broll.split(",") if q.strip()]
    queries = supplied or [str(q).strip() for q in (data.get("broll_queries") or []) if str(q).strip()]
    data["broll_queries"] = _specify_broll_queries(queries, lang)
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
        "thumb_text": {"type": "string"},
        "broll_queries": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["title", "description", "hashtags", "broll_queries"],
}


def _strip_stray_escapes(text: str) -> str:
    """Drop a backslash the model put before a quote (`McDonald\\'s` -> `McDonald's`).

    A doubled-escaped quote is valid JSON, so it parses to a literal backslash and would be
    published verbatim in the title/description. Only `\\'` and `\\"` are touched."""
    return text.replace("\\'", "'").replace('\\"', '"')


def derive_listing(narration: str, lang: str) -> dict:
    """One best-effort call for the whole listing: a catchy title + one-line description + hashtags
    (all in the target language) plus 4 English b-roll keywords. Folding these into a single call
    keeps the per-video LLM work small (important on low-RAM machines). Returns {} on failure.
    Non-English uses the (better-multilingual) translation model, so a Hindi run stays on ONE model."""
    language = LANG_NAMES.get(lang, "English")
    model = TRANSLATE_MODEL if lang in SCRIPT_RULES else OLLAMA_MODEL
    prompt = (
        f"For this short video script return JSON (title, description and thumb_text in {language}; "
        f"hashtags and broll_queries in English).\n"
        f"- title: {copy_style.TITLE_GUIDANCE}\n"
        f"- description: {copy_style.DESCRIPTION_GUIDANCE}\n"
        f"- hashtags: {copy_style.HASHTAG_GUIDANCE}\n"
        f"- thumb_text: {copy_style.THUMB_TEXT_GUIDANCE}\n"
        f"- broll_queries: 4 short ENGLISH search terms that literally depict THIS script's "
        f"subject (specific, not generic). Avoid bare words like 'money'/'city'; name the "
        f"country/context (for a U.S. topic use American imagery, e.g. 'US dollar bills', "
        f"'american supermarket aisle'). Modern, cinematic.\n"
        f"{SCRIPT_RULES.get(lang, '')} "
        'Return JSON {"title":"...","description":"...","hashtags":[...],"thumb_text":"...","broll_queries":[...]} only.'
        "\n\nScript:\n" + narration[:1200]
    )
    out = _ollama_generate(prompt, _LISTING_SCHEMA, 0.5, model=model)
    if not out:
        return {}
    for key in ("title", "description", "thumb_text"):
        if isinstance(out.get(key), str):
            out[key] = _strip_stray_escapes(out[key])
    return out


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


_MD_MARKS = re.compile(r"\*\*|__|~~|`")


def _clean_script_markup(text: str) -> str:
    """Strip markdown emphasis and bracketed stage directions from a pasted script so the
    voiceover and captions contain ONLY the spoken words.

    Pasted scripts commonly include section labels and timecodes like ``**[0:00–0:08 | Hook]**``
    or ``[Ending]`` and markdown ``**bold**`` / ``# headings`` — none of which should be read
    aloud. Whole-line brackets are dropped; real narration (even when bold) is kept verbatim.
    """
    out: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        # Drop a leading markdown heading marker, list bullet, or blockquote.
        line = re.sub(r"^\s*(#+\s*|[-*+]\s+|>\s*)", "", line)
        # Remove bold/italic/code/strikethrough markers anywhere.
        line = _MD_MARKS.sub("", line).replace("*", "").strip()
        # A line that is entirely a bracketed direction (timecode / [Hook] / …) is not spoken.
        if line.startswith("[") and line.endswith("]"):
            continue
        # Remove any inline bracketed timecodes/labels that remain, then keep the words.
        line = re.sub(r"\[[^\]]*\]", "", line).strip()
        if line:
            out.append(line)
    return "\n".join(out)


def build_script(
    text: str, title: str, broll: list[str], lang: str,
    cap_words: int | None = None,
) -> dict:
    """Turn a user-supplied script into a video. The script is used verbatim when it is already in
    the selected language; otherwise it is translated into that language first (so a Hindi voice
    never has to read English text). B-roll keywords are derived if the caller gave none."""
    emit({"type": "progress", "stage": "script", "label": "Preparing your script", "pct": 8})
    text = _clean_script_markup(text)  # strip stage directions/markdown before voicing/captioning
    # Author's own line breaks are the trim unit. Capping AFTER the sentence split would treat
    # "Which item would you miss most? Comment below." as two lines and keep only the useless
    # "Comment below.", throwing away the question that drives the comments.
    blocks = [b.strip() for b in re.split(r"[\r\n]+", text) if b.strip()]
    if not blocks:
        fail("The provided script is empty.")

    # Verbatim scripts used to bypass the length cap entirely, which is why hand-written and
    # externally-supplied scripts kept shipping at 21-24s long after the pipeline was retuned to
    # 14-18s. Trim here too, always keeping the last block (the comment-question). Pass
    # cap_words=None (CLI: --full-length) to keep a script exactly as written.
    if cap_words:
        capped = _cap_body_words(blocks, budget=cap_words)
        if capped != blocks:
            emit({"type": "log", "message":
                  f"Trimmed the supplied script from {len(blocks)} to {len(capped)} lines "
                  f"(~{cap_words}-word budget). Use --full-length to keep it verbatim."})
            blocks = capped

    lines: list[str] = []
    for block in blocks:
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
    data["thumb_text"] = str(meta.get("thumb_text") or "").strip() or copy_style.thumb_text_from_title(
        data["title"]
    )
    if lang in SCRIPT_RULES:
        data["title"] = _sanitize_native(data["title"], lang)
        data["description"] = _sanitize_native(data["description"], lang)
        data["thumb_text"] = _sanitize_native(data["thumb_text"], lang)

    queries = [q for q in broll if q and _is_english_query(q)]
    if not queries:
        queries = [str(q).strip() for q in (meta.get("broll_queries") or [])
                   if _is_english_query(str(q).strip())]
    # Qualify country-ambiguous terms (e.g. "money") so the b-roll matches the script's context.
    data["broll_queries"] = _specify_broll_queries(queries, lang)  # empty -> English defaults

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


# Country-ambiguous stock terms: a bare "money"/"cash" query makes Pexels return whatever
# currency it has (a U.S. inflation script pulled Philippine pesos). Qualify these for
# English/U.S. content so the footage matches the script's context.
_MONEY_TERM = re.compile(r"\b(money|cash|currency|bank ?notes?|dollar bills?|dollars?|coins?)\b", re.I)
_COUNTRY_ADJ = re.compile(
    r"\b(american|america|u\.?s\.?a?|british|uk|indian|european|euro|japanese|chinese|"
    r"canadian|australian|mexican|philippine|filipino|russian|korean|german|french)\b",
    re.I,
)


def _specify_broll_queries(queries: list[str], lang: str = "en") -> list[str]:
    """Disambiguate country-sensitive stock queries so Pexels returns on-context footage.

    For English content (the default U.S. niche), qualify bare currency terms with "american"
    when no country is named — preventing e.g. "money" from returning foreign banknotes. Queries
    that already name a country, and non-money queries, pass through unchanged. Non-English
    content is left alone (its imagery shouldn't be forced to American currency)."""
    if lang != "en":
        return list(queries)
    out: list[str] = []
    for q in queries:
        s = (q or "").strip()
        if s and _MONEY_TERM.search(s) and not _COUNTRY_ADJ.search(s):
            s = f"american {s}"
        if s:
            out.append(s)
    return out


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


def _broll_video(q: str, per: float, dest: Path, used: set[str] | None = None) -> bool:
    # Larger HD pool, portrait-first: more choice + crisper footage = a more modern look.
    data = _pexels_get("videos/search?per_page=15&orientation=portrait&size=large&query=" + urllib.parse.quote(q))
    # Prefer genuinely vertical clips (tall source crops cleaner to 9:16 than a landscape pan).
    vids = sorted(
        data.get("videos") or [],
        key=lambda v: (v.get("height", 0) < v.get("width", 1)),  # portrait clips first
    )
    for vid in vids:
        if used is not None and str(vid.get("id")) in used:
            continue  # already used this source in another segment — keep variety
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
            if used is not None:
                used.add(str(vid.get("id")))
            return True
        dest.unlink(missing_ok=True)  # drop a corrupt/partial encode
    return False


def _broll_photo(q: str, per: float, dest: Path, used: set[str] | None = None) -> bool:
    data = _pexels_get("v1/search?per_page=15&orientation=portrait&query=" + urllib.parse.quote(q))
    for photo in data.get("photos") or []:
        if used is not None and str(photo.get("id")) in used:
            continue  # already used this source in another segment — keep variety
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
            if used is not None:
                used.add(str(photo.get("id")))
            return True
        dest.unlink(missing_ok=True)  # drop a corrupt/partial encode
    return False


# Cap on distinct clips fetched per video — enough for variety on a 30-60s Short without an
# unbounded number of Pexels downloads.
_MAX_BROLL_CLIPS = 24


def fetch_broll(queries: list[str], dur: float, outdir: Path) -> Path | None:
    if not PEXELS_API_KEY:
        return None
    queries = [q.strip() for q in queries if q and _is_english_query(q.strip())][:5] or [
        "business technology office", "city skyline night", "data center servers",
    ]
    # Consistent fast pacing: each visual holds ~CUT_SECONDS, then cuts. Fetch a DISTINCT clip for
    # every segment (no repeated footage) — video preferred, stills only as a fallback.
    per = min(brand.CUT_SECONDS, dur)
    nseg = min(_MAX_BROLL_CLIPS, max(len(queries), math.ceil(dur / per)))
    used_sources: set[str] = set()
    prepared: list[Path] = []
    attempts = 0
    while len(prepared) < nseg and attempts < nseg * 3:
        i = len(prepared)
        q = queries[attempts % len(queries)]  # rotate queries so variety spans all topics
        attempts += 1
        dest = outdir / f"bclip_{i}.mp4"
        ok = False
        for variant in _q_variants(q, i):  # pretty query first, plain query as fallback
            try:
                # Always prefer video; a still is only a fallback when no fresh video is found.
                ok = _broll_video(variant, per, dest, used_sources) or _broll_photo(
                    variant, per, dest, used_sources
                )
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
    emit({"type": "log", "message": f"Fetched {len(prepared)} distinct B-roll clips."})

    # Lay the distinct clips end to end. If they don't fully cover the narration (rare — e.g. Pexels
    # ran dry), cycle the ones we have as a last resort rather than fail.
    seq, total = [], 0.0
    idx = 0
    while total < dur:
        seq.append(prepared[idx % len(prepared)])
        total += per
        idx += 1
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
    # Subscribe ask goes near the TOP and EARLY (see brand.SUBSCRIBE_CUE_*): it must land inside
    # the ~5s the average viewer actually stays. Appended last so it draws over the background but
    # in its own time window; it never collides with the bottom captions.
    cue = cap.build_subscribe_cue(outdir, "short", dur, lang)
    if cue is not None:
        overlays.append(cue)
    # Always-on channel mark (see brand.SERIES_BADGE_*): the format-recognition signal that makes
    # a returning viewer know this is the same channel before the voiceover starts.
    badge = cap.build_series_badge(outdir, "short", dur, lang)
    if badge is not None:
        overlays.append(badge)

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
    ap.add_argument("--niche", default="",
                    help=f"narrow the topic WITHIN the channel niche ({brand.CHANNEL_NICHE}); "
                         "empty means the whole niche")
    ap.add_argument("--trending", action="store_true",
                    help="auto-source a trending U.S. topic from Google Trends/News (ignored if --topic given)")
    ap.add_argument("--lang", default="en", choices=["en", "hi", "ar"], help="voiceover/script/caption language")
    ap.add_argument("--script", default="", help="use this exact script verbatim (skips LLM scripting)")
    ap.add_argument("--script-file", default="", help="read the verbatim script from this file")
    ap.add_argument("--title", default="", help="optional title when using --script (else first line)")
    ap.add_argument("--full-length", action="store_true",
                    help="with --script: keep the supplied script exactly, skipping the word budget")
    ap.add_argument("--broll", default="", help="optional comma-separated English b-roll keywords")
    ap.add_argument("--preset", default="", choices=["", "trending"],
                    help="'trending' adds the optional branded intro/outro to the script")
    ap.add_argument("--hook", default="",
                    help="custom opening hook line (Create/Trending); becomes the first spoken line")
    ap.add_argument("--research", action="store_true",
                    help="ground the script in current Google News headlines about the topic (accuracy)")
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
            script = build_script(
                script_text, args.title, broll, args.lang,
                cap_words=None if args.full_length else SCRIPT_WORD_BUDGET,
            )
            topic = script["title"]
        else:
            if not args.topic.strip():
                if args.trending:
                    import trending

                    emit({"type": "progress", "stage": "script",
                          "label": "Finding a trending U.S. topic", "pct": 3})
                    # Pass the niche straight through: trending.py always constrains to the
                    # channel's vertical, and --niche narrows further WITHIN it. Blanking it here
                    # was what let general US news in and kept the channel unclassifiable.
                    topic = trending.pick_trending_topic(args.niche, args.lang)
                    emit({"type": "progress", "stage": "script",
                          "label": f"Topic: {topic}", "pct": 6})
                else:
                    topic = pick_topic(args.niche or brand.CHANNEL_NICHE)
            # No spoken branded intro — the hook opens the video (Shorts retention). Trending only
            # appends the branded follow line as the outro, after the comment-question ending.
            intro = ""
            outro = TRENDING_OUTRO if args.preset == "trending" else ""
            # Ground the script in real, current news headlines about the topic (accuracy).
            # ALWAYS on for --trending: the hook asks for a concrete opening fact, and an
            # ungrounded model will invent the figure rather than omit it. The topic came from
            # the news feeds anyway, so grounding it in those headlines costs one extra request.
            facts = ""
            if args.research or args.trending:
                import trending

                emit({"type": "progress", "stage": "script",
                      "label": "Researching current news", "pct": 7})
                headlines = trending.fetch_news_for(topic)
                # Thin or off-topic "research" is worse than none: the rental-car topic returned
                # three headlines about the Fed, credit cards and NY insurance, and the model
                # answered with an invented Avis fee. Below the bar we render ungrounded, which
                # leaves the fact gate to force a hook with no specifics in it.
                if fact_gate.enough_grounding(headlines, topic):
                    facts = _facts_block(headlines)
                    emit({"type": "log", "message":
                          f"Grounded the script in {len(headlines)} current news headlines."})
                else:
                    emit({"type": "log", "message":
                          f"Only {len(headlines)} usable headlines for this topic — too thin to "
                          "ground specifics. Writing without figures or brand names."})
            script = write_script(
                topic, args.lang, intro=intro, outro=outro, hook=args.hook,
                facts=facts, broll=args.broll
            )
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
        # Brand-consistent audio: ducked music bed + intro sting (no-op unless you add assets).
        short = audio_branding.apply(short, outdir)

        tags = finalize_hashtags([str(t) for t in (script.get("hashtags") or [])])
        # Ready-to-post caption file (title, optional description, hashtags).
        desc = (script.get("description") or "").strip()
        parts = [script["title"]]
        if desc and desc != script["title"]:
            parts.append(desc)
        parts.append(" ".join(tags))
        (outdir / "caption.txt").write_text("\n\n".join(parts) + "\n", encoding="utf-8")
        # Creator-style branded cover from a frame of the finished short + the bold hook text.
        # Generated as a DOWNLOADABLE thumbnail (thumb.jpg) only — no longer baked into the
        # video's opening frame (the poster intro was removed at the user's request).
        thumb_url = None
        # Base the cover on the caption-free background so burned-in captions don't ghost through.
        thumb = thumbnail.build(
            bg, script.get("thumb_text") or "", outdir / "thumb.jpg", args.lang,
            at=min(1.2, dur * 0.3),
        )
        if thumb:
            thumb_url = f"/api/clips/{outdir.name}/{thumb.name}"
        emit(
            {
                "type": "clip",
                "index": 1,
                "title": script["title"],
                "description": desc,
                "file": short.name,
                "url": f"/api/clips/{outdir.name}/{short.name}",
                "thumbnail": thumb_url,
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
