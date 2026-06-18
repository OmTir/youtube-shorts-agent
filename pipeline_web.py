#!/usr/bin/env python3
"""Web-facing pipeline orchestrator for the YouTube Shorts agent.

Runs the full pipeline and emits newline-delimited JSON progress to stdout so the
Next.js API route can stream it to the browser via Server-Sent Events:

    download (yt-dlp) -> transcribe (faster-whisper) -> highlights (Ollama qwen3:8b)
    -> cut + reframe to 9:16 + burn captions (ffmpeg)

Usage:
    python pipeline_web.py "<youtube-url>" --max-clips 5 --out output

Emitted JSON line types (one per line, flushed):
    {"type":"job","id":"job-xxxxxxxx"}
    {"type":"progress","stage":"download|transcribe|highlights|render","label":str,"pct":float}
    {"type":"log","message":str}
    {"type":"clip","index":int,"title":str,"file":str,"url":str,"duration":float}
    {"type":"done","count":int}
    {"type":"error","message":str}
"""

from __future__ import annotations

import argparse
import functools
import json
import os
import re
import subprocess
import sys
import urllib.request
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import NoReturn

import pipeline_db

_RECORDER: "pipeline_db.Recorder | None" = None


def emit(obj: dict) -> None:
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()
    if _RECORDER is not None:
        _RECORDER.handle(obj)


def fail(message: str) -> NoReturn:
    emit({"type": "error", "message": message})
    sys.exit(1)


OLLAMA_HOST = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434")
# Default to a small, fast, NON-reasoning instruct model. On 8 GB CPU, qwen3 (a reasoning
# model) emits long thinking traces even with think:false — minutes per call. llama3.2:3b
# answers directly and fits easily. Override with OLLAMA_MODEL (e.g. qwen3:8b after a GPU upgrade).
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "llama3.2:3b")


def ollama_generate(prompt: str) -> str:
    """Call the local Ollama HTTP API. num_gpu=0 forces CPU — the Metal backend in this
    Ventura-compatible Ollama build (0.30.10) crashes (GGML_ASSERT(buf_dst), llama.cpp #17869)."""
    body: dict = {
        "model": OLLAMA_MODEL,
        "prompt": prompt,
        "stream": False,
        "options": {"num_gpu": 0, "temperature": 0.4},
    }
    if OLLAMA_MODEL.startswith("qwen3"):  # reasoning model — try to suppress thinking
        body["think"] = False
    payload = json.dumps(body).encode()
    req = urllib.request.Request(
        f"{OLLAMA_HOST}/api/generate",
        data=payload,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=1800) as resp:
            data = json.loads(resp.read())
    except Exception as exc:  # noqa: BLE001
        fail(f"Could not reach Ollama at {OLLAMA_HOST} ({exc}). Is `ollama serve` running?")
    if data.get("error"):
        fail(f"Ollama error: {data['error']}")
    text = data.get("response", "")
    return re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL)  # strip any reasoning


@dataclass
class Seg:
    start: float
    end: float
    text: str


def srt_time(t: float) -> str:
    ms = int(round(max(0.0, t) * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def parse_time(v: str) -> float | None:
    v = v.strip()
    if re.fullmatch(r"\d+(\.\d+)?", v):
        return float(v)
    m = re.fullmatch(r"(\d+):(\d{1,2})(?::(\d{1,2}))?", v)
    if not m:
        return None
    h_or_m, mid, last = m.group(1), m.group(2), m.group(3)
    if last is not None:  # H:M:S
        return int(h_or_m) * 3600 + int(mid) * 60 + int(last)
    return int(h_or_m) * 60 + int(mid)  # M:S


# --------------------------------------------------------------------------- #
# Stage 1 — download
# --------------------------------------------------------------------------- #
def download(url: str, outdir: Path) -> tuple[Path, str]:
    from yt_dlp import YoutubeDL

    def hook(d: dict) -> None:
        if d.get("status") == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            done = d.get("downloaded_bytes") or 0
            frac = (done / total) if total else 0
            emit(
                {
                    "type": "progress",
                    "stage": "download",
                    "label": "Downloading video",
                    "pct": round(4 + frac * 18, 1),
                }
            )

    opts = {
        "format": "bv*[ext=mp4][height<=1080]+ba[ext=m4a]/b[ext=mp4]/b",
        "merge_output_format": "mp4",
        "outtmpl": str(outdir / "source.%(ext)s"),
        "progress_hooks": [hook],
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
    }
    with YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)

    target = outdir / "source.mp4"
    if not target.exists():
        candidates = sorted(outdir.glob("source.*"))
        if not candidates:
            fail("Download finished but no video file was produced.")
        target = candidates[0]
    return target, (info.get("title") or "video")


# --------------------------------------------------------------------------- #
# Stage 2 — transcribe
# --------------------------------------------------------------------------- #
def transcribe(video: Path) -> list[Seg]:
    from faster_whisper import WhisperModel

    emit({"type": "progress", "stage": "transcribe", "label": "Loading model", "pct": 24})
    model = WhisperModel("base", device="cpu", compute_type="int8")
    segments, info = model.transcribe(str(video), word_timestamps=True)
    duration = getattr(info, "duration", 0) or 0

    segs: list[Seg] = []
    for s in segments:
        segs.append(Seg(float(s.start), float(s.end), s.text.strip()))
        pct = 26 + (s.end / duration) * 28 if duration else 40
        emit(
            {
                "type": "progress",
                "stage": "transcribe",
                "label": f"Transcribing… {int(s.end)}s",
                "pct": round(min(54, pct), 1),
            }
        )
    emit({"type": "progress", "stage": "transcribe", "label": "Transcription complete", "pct": 55})
    return segs


# --------------------------------------------------------------------------- #
# Stage 3 — highlight selection (local LLM)
# --------------------------------------------------------------------------- #
PROMPT_TEMPLATE = """You analyze a timestamped transcript and select the best YouTube Shorts.

Find up to {max_clips} clips. Each must be 20-60 seconds, have a strong hook, contain a
complete thought (never cut mid-idea), and be educational or entertaining.

Use ONLY timestamps (in seconds) that appear in the transcript. For each clip output EXACTLY:

START: <seconds>
END: <seconds>
TITLE: <short catchy title>

Transcript:
{transcript}
"""

CLIP_RE = re.compile(
    r"START:\s*([0-9:.]+)\s*\n\s*END:\s*([0-9:.]+)\s*\n\s*TITLE:\s*([^\n]+)", re.IGNORECASE
)


def parse_clips(text: str) -> list[tuple[float, float, str]]:
    clips: list[tuple[float, float, str]] = []
    for m in CLIP_RE.finditer(text):
        start = parse_time(m.group(1))
        end = parse_time(m.group(2))
        title = m.group(3).strip().strip("*\"'")
        if start is None or end is None or end <= start:
            continue
        clips.append((start, end, title))
    return clips


def select_highlights(segs: list[Seg], max_clips: int) -> list[tuple[float, float, str]]:
    emit({"type": "progress", "stage": "highlights", "label": "Analyzing transcript (qwen3:8b)", "pct": 58})
    transcript = "\n".join(f"{s.start:.1f}-{s.end:.1f}: {s.text}" for s in segs)
    prompt = PROMPT_TEMPLATE.format(max_clips=max_clips, transcript=transcript)

    response = ollama_generate(prompt)
    clips = parse_clips(response)[:max_clips]
    if not clips:
        fail("The model did not return any usable clips from the transcript.")
    emit(
        {
            "type": "progress",
            "stage": "highlights",
            "label": f"Selected {len(clips)} highlight(s)",
            "pct": 64,
        }
    )
    return clips


# --------------------------------------------------------------------------- #
# Stage 4 — cut + reframe + caption
# --------------------------------------------------------------------------- #
CAPTION_STYLE = (
    "FontName=Helvetica,Fontsize=15,Bold=1,PrimaryColour=&H00FFFFFF,"
    "OutlineColour=&HC0000000,BorderStyle=1,Outline=2,Shadow=0,Alignment=2,MarginV=70"
)
BASE_VF = "crop=ih*9/16:ih,scale=1080:1920,setsar=1"


@functools.lru_cache(maxsize=1)
def captions_supported() -> bool:
    """True only if this ffmpeg build has the libass `subtitles` filter."""
    try:
        out = subprocess.run(
            ["ffmpeg", "-hide_banner", "-filters"], capture_output=True, text=True
        )
        return " subtitles " in out.stdout
    except Exception:  # noqa: BLE001
        return False


def run_ffmpeg(source: Path, start: float, dur: float, vf: str, out: Path, cwd: Path):
    cmd = [
        "ffmpeg", "-nostdin", "-loglevel", "error", "-y",
        "-ss", f"{start:.3f}", "-i", str(source.resolve()),
        "-t", f"{dur:.3f}",
        "-vf", vf,
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
        "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart",
        out.name,
    ]
    return subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True)


def write_clip_srt(segs: list[Seg], start: float, end: float, path: Path) -> bool:
    lines: list[str] = []
    idx = 1
    for s in segs:
        if s.end <= start or s.start >= end:
            continue
        cs = max(0.0, s.start - start)
        ce = min(end - start, s.end - start)
        if ce <= cs or not s.text:
            continue
        lines.append(f"{idx}\n{srt_time(cs)} --> {srt_time(ce)}\n{s.text}\n")
        idx += 1
    if not lines:
        return False
    path.write_text("\n".join(lines), encoding="utf-8")
    return True


@functools.lru_cache(maxsize=1)
def overlay_captions_available() -> bool:
    try:
        import captions_overlay  # noqa: F401

        return True
    except Exception:  # noqa: BLE001
        return False


def clip_caption_lines(
    segs: list[Seg], start: float, end: float, dur: float
) -> list[tuple[str, float, float]]:
    """Subtitle lines overlapping [start, end], with times relative to the clip start."""
    lines: list[tuple[str, float, float]] = []
    for s in segs:
        if s.end <= start or s.start >= end or not s.text:
            continue
        cs = max(0.0, s.start - start)
        ce = min(dur, s.end - start)
        if ce > cs:
            lines.append((s.text, cs, ce))
    return lines


def render_with_overlays(
    source: Path,
    start: float,
    dur: float,
    lines: list[tuple[str, float, float]],
    out: Path,
    cwd: Path,
    prefix: str,
) -> bool:
    """Burn captions via Pillow-rendered PNGs composited with ffmpeg's overlay filter."""
    from captions_overlay import build_caption_overlays

    overlays = build_caption_overlays(lines, cwd, prefix)
    if not overlays:
        return False

    cmd = [
        "ffmpeg", "-nostdin", "-loglevel", "error", "-y",
        "-ss", f"{start:.3f}", "-t", f"{dur:.3f}", "-i", str(source.resolve()),
    ]
    for ov in overlays:
        cmd += ["-loop", "1", "-i", ov.name]

    fc = f"[0:v]{BASE_VF}[v0];"
    prev = "v0"
    for idx, ov in enumerate(overlays, start=1):
        nxt = f"v{idx}"
        fc += (
            f"[{prev}][{idx}:v]overlay=0:{ov.y}:"
            f"enable='between(t,{ov.start:.2f},{ov.end:.2f})'[{nxt}];"
        )
        prev = nxt
    fc = fc.rstrip(";")

    cmd += [
        "-filter_complex", fc, "-map", f"[{prev}]", "-map", "0:a?",
        "-t", f"{dur:.3f}",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
        "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart",
        out.name,
    ]
    proc = subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True)
    return proc.returncode == 0 and out.exists()


def render(
    source: Path,
    segs: list[Seg],
    clips: list[tuple[float, float, str]],
    outdir: Path,
) -> int:
    n = len(clips)
    made = 0
    if captions_supported():
        caps_mode = "libass"
    elif overlay_captions_available():
        caps_mode = "overlay"
    else:
        caps_mode = "none"
    if caps_mode == "none":
        emit({"type": "log", "message": "No caption renderer available — clips will have no captions."})

    for i, (start, end, title) in enumerate(clips, start=1):
        base = 65 + (i - 1) / n * 34
        emit(
            {
                "type": "progress",
                "stage": "render",
                "label": f"Rendering clip {i}/{n}: {title}",
                "pct": round(base, 1),
            }
        )

        out = outdir / f"clip-{i}.mp4"
        dur = end - start
        lines = clip_caption_lines(segs, start, end, dur)

        # Try the captioned render for this mode; always fall back to a plain reframe.
        ok = False
        if caps_mode == "overlay" and lines:
            ok = render_with_overlays(source, start, dur, lines, out, outdir, f"clip-{i}")
        elif caps_mode == "libass" and lines:
            srt_path = outdir / f"clip-{i}.srt"
            if write_clip_srt(segs, start, end, srt_path):
                vf = f"{BASE_VF},subtitles={srt_path.name}:force_style='{CAPTION_STYLE}'"
                proc = run_ffmpeg(source, start, dur, vf, out, outdir)
                ok = proc.returncode == 0 and out.exists()

        if not ok:
            proc = run_ffmpeg(source, start, dur, BASE_VF, out, outdir)
            ok = proc.returncode == 0 and out.exists()

        if not ok:
            emit({"type": "log", "message": f"Clip {i} failed to render: {proc.stderr[:200]}"})
            continue

        made += 1
        emit(
            {
                "type": "clip",
                "index": i,
                "title": title,
                "file": out.name,
                "url": f"/api/clips/{outdir.name}/{out.name}",
                "duration": round(end - start, 1),
            }
        )
    return made


def main() -> None:
    ap = argparse.ArgumentParser(description="Web pipeline orchestrator (emits JSON progress).")
    ap.add_argument("url")
    ap.add_argument("--max-clips", type=int, default=5)
    ap.add_argument("--out", default="output")
    ap.add_argument("--source", default="cli", choices=["cli", "web"])
    args = ap.parse_args()

    job = f"job-{uuid.uuid4().hex[:8]}"
    outdir = Path(args.out) / job
    outdir.mkdir(parents=True, exist_ok=True)
    emit({"type": "job", "id": job})

    global _RECORDER
    _RECORDER = pipeline_db.Recorder(
        job_key=job,
        url=args.url,
        max_clips=args.max_clips,
        source=args.source,
        model=OLLAMA_MODEL,
    )

    try:
        emit({"type": "progress", "stage": "download", "label": "Starting", "pct": 2})
        source, title = download(args.url, outdir)
        _RECORDER.set_video(title, str(source))
        segs = transcribe(source)
        if not segs:
            fail("Transcription produced no text.")
        clips = select_highlights(segs, args.max_clips)
        made = render(source, segs, clips, outdir)
        if made == 0:
            fail("No clips could be rendered.")
        emit({"type": "done", "count": made})
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001 - surface any failure to the UI
        fail(f"{type(exc).__name__}: {exc}")
    finally:
        _RECORDER.close()


if __name__ == "__main__":
    main()
