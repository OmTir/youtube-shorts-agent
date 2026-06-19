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

The "script" field MUST be an array of 6 to 8 spoken sentences (90-120 words total), in order:
1) a scroll-stopping hook,
2-6) concrete, valuable points (tips, facts, steps) — conversational, specific, no fluff,
last) a short call to action.
Each sentence 10-20 words, plain text to be read aloud. NO emojis, NO bullet symbols, NO numbering.
{extra}
Also provide:
- title: catchy, max 8 words.
- description: one line.
- hashtags: 6-8 lowercase tags, no '#'.
- broll_queries: 4 short (2-3 word) visual search terms, e.g. "city skyline timelapse", "typing laptop closeup".

Return JSON only with keys: title, script, description, hashtags, broll_queries.
Topic: {topic}
"""


def ollama_json(prompt: str, schema: dict, temperature: float = 0.6) -> dict:
    body = json.dumps(
        {
            "model": OLLAMA_MODEL,
            "prompt": prompt,
            "stream": False,
            "format": schema,
            "options": {"num_gpu": 0, "temperature": temperature},
            **({"think": False} if OLLAMA_MODEL.startswith("qwen3") else {}),
        }
    ).encode()
    req = urllib.request.Request(
        f"{OLLAMA_HOST}/api/generate", data=body, headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(req, timeout=1800) as resp:
            data = json.loads(resp.read())
    except Exception as exc:  # noqa: BLE001
        fail(f"Could not reach Ollama at {OLLAMA_HOST} ({exc}). Is `ollama serve` running?")
    if data.get("error"):
        fail(f"Ollama error: {data['error']}")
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
    fail("The model did not return a usable script.")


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


def write_script(topic: str, lang: str = "en") -> dict:
    emit({"type": "progress", "stage": "script", "label": "Writing script", "pct": 8})
    language = LANG_NAMES.get(lang, "English")
    data = ollama_json(
        SCRIPT_PROMPT.format(topic=topic, language=language, extra=""), SCRIPT_SCHEMA, temperature=0.6
    )
    narration = _narration_from(data)

    # The small model sometimes writes too little; nudge once for a fuller script.
    if len(narration.split()) < 40:
        emit({"type": "progress", "stage": "script", "label": "Expanding script", "pct": 12})
        data = ollama_json(
            SCRIPT_PROMPT.format(
                topic=topic,
                language=language,
                extra="IMPORTANT: write the FULL 6-8 sentences (90-120 words). Do not stop after one line.",
            ),
            SCRIPT_SCHEMA,
            temperature=0.7,
        )
        narration = _narration_from(data) or narration

    if not narration:
        fail("Script had no narration.")
    data["title"] = (data.get("title") or topic).strip()[:80]
    data["narration"] = narration
    sc = data.get("script")
    if isinstance(sc, list) and sc:
        data["script_lines"] = [str(s).strip() for s in sc if str(s).strip()]
    else:
        data["script_lines"] = [p.strip() for p in re.split(r"(?<=[.!?।])\s+", narration) if p.strip()]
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


def _broll_video(q: str, per: float, dest: Path) -> bool:
    data = _pexels_get("videos/search?per_page=3&orientation=portrait&size=medium&query=" + urllib.parse.quote(q))
    for vid in data.get("videos") or []:
        mp4s = [vf for vf in vid.get("video_files", []) if vf.get("file_type") == "video/mp4" and vf.get("height")]
        mp4s.sort(key=lambda vf: vf["height"])
        pick = next((vf for vf in mp4s if vf["height"] >= 1280), mp4s[-1] if mp4s else None)
        if not pick:
            continue
        raw = dest.with_suffix(".src.mp4")
        _download(pick["link"], raw)
        subprocess.run(
            ["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-i", str(raw), "-t", f"{per:.2f}",
             "-vf", _REFRAME, "-an", "-r", "30", "-c:v", "libx264", "-preset", "veryfast",
             "-pix_fmt", "yuv420p", str(dest)],
            capture_output=True, text=True,
        )
        raw.unlink(missing_ok=True)
        if dest.exists():
            return True
    return False


def _broll_photo(q: str, per: float, dest: Path) -> bool:
    data = _pexels_get("v1/search?per_page=3&orientation=portrait&query=" + urllib.parse.quote(q))
    for photo in data.get("photos") or []:
        src = photo.get("src", {})
        link = src.get("portrait") or src.get("large2x") or src.get("original")
        if not link:
            continue
        raw = dest.with_suffix(".src.jpg")
        _download(link, raw)
        frames = max(1, int(per * 30))
        # Ken Burns slow zoom on a still photo.
        vf = (
            "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,"
            f"zoompan=z='min(zoom+0.0010,1.18)':d={frames}:s=1080x1920:fps=30,setsar=1"
        )
        subprocess.run(
            ["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-loop", "1", "-i", str(raw),
             "-t", f"{per:.2f}", "-vf", vf, "-r", "30", "-c:v", "libx264", "-preset", "veryfast",
             "-pix_fmt", "yuv420p", str(dest)],
            capture_output=True, text=True,
        )
        raw.unlink(missing_ok=True)
        if dest.exists():
            return True
    return False


def fetch_broll(queries: list[str], dur: float, outdir: Path) -> Path | None:
    if not PEXELS_API_KEY:
        return None
    queries = [q for q in queries if q][:5] or ["business technology office"]
    per = max(3.0, dur / len(queries))
    prepared: list[Path] = []
    for i, q in enumerate(queries):
        dest = outdir / f"bclip_{i}.mp4"
        want_video = i % 2 == 0  # alternate videos and photos for variety
        try:
            ok = _broll_video(q, per, dest) if want_video else _broll_photo(q, per, dest)
            if not ok:  # fall back to the other media type
                ok = _broll_photo(q, per, dest) if want_video else _broll_video(q, per, dest)
            if ok and dest.exists():
                prepared.append(dest)
        except Exception as exc:  # noqa: BLE001
            emit({"type": "log", "message": f"B-roll '{q}' skipped: {exc}"})
    if not prepared:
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
    return bg if bg.exists() else None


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
    # No top headline — only the bottom captions are burned in.
    overlays = list(cap.build_caption_overlays(lines, outdir, "short", lang))

    out = outdir / "short.mp4"
    cmd = ["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-i", bg.name, "-i", wav.name]
    for ov in overlays:
        cmd += ["-loop", "1", "-i", ov.name]

    # Slightly darken + saturate the footage so white captions/headline stay readable and "pop".
    fc = "[0:v]scale=1080:1920,setsar=1,eq=brightness=-0.06:contrast=1.05:saturation=1.12[v0];"
    prev = "v0"
    for idx, ov in enumerate(overlays, start=2):  # inputs: 0=bg, 1=audio, 2..=png overlays
        nxt = f"v{idx}"
        fc += (
            f"[{prev}][{idx}:v]overlay=0:{ov.y}:"
            f"enable='between(t,{ov.start:.2f},{ov.end:.2f})'[{nxt}];"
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
    ap.add_argument("--out", default="output")
    ap.add_argument("--source", default="cli", choices=["cli", "web"])
    args = ap.parse_args()

    job = f"short-{uuid.uuid4().hex[:8]}"
    outdir = Path(args.out) / job
    outdir.mkdir(parents=True, exist_ok=True)
    emit({"type": "job", "id": job})

    topic = args.topic.strip() or "(auto)"
    global _RECORDER
    _RECORDER = pipeline_db.Recorder(
        job_key=job, url=f"topic:{topic}", max_clips=1, source=args.source, model=OLLAMA_MODEL
    )

    try:
        if not args.topic.strip():
            topic = pick_topic(args.niche)
        _RECORDER.set_video(topic, None)

        script = write_script(topic, args.lang)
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
