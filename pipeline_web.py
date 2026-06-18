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
import json
import re
import shutil
import subprocess
import sys
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import NoReturn


def emit(obj: dict) -> None:
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


def fail(message: str) -> NoReturn:
    emit({"type": "error", "message": message})
    sys.exit(1)


def ollama_bin() -> str:
    for c in (Path.home() / ".local/bin/ollama", Path("/usr/local/bin/ollama")):
        if c.exists():
            return str(c)
    found = shutil.which("ollama")
    if found:
        return found
    fail("Ollama binary not found (expected ~/.local/bin/ollama).")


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

    result = subprocess.run(
        [ollama_bin(), "run", "qwen3:8b", "--hidethinking"],
        input=prompt,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        fail(f"Ollama failed: {result.stderr[:400]}")

    clips = parse_clips(result.stdout)[:max_clips]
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


def render(
    source: Path,
    segs: list[Seg],
    clips: list[tuple[float, float, str]],
    outdir: Path,
) -> int:
    n = len(clips)
    made = 0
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

        srt_path = outdir / f"clip-{i}.srt"
        has_caps = write_clip_srt(segs, start, end, srt_path)

        vf = "crop=ih*9/16:ih,scale=1080:1920,setsar=1"
        if has_caps:
            vf += f",subtitles={srt_path.name}:force_style='{CAPTION_STYLE}'"

        out = outdir / f"clip-{i}.mp4"
        cmd = [
            "ffmpeg", "-nostdin", "-loglevel", "error", "-y",
            "-ss", f"{start:.3f}", "-i", str(source.resolve()),
            "-t", f"{end - start:.3f}",
            "-vf", vf,
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
            "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart",
            out.name,
        ]
        proc = subprocess.run(cmd, cwd=str(outdir), capture_output=True, text=True)
        if proc.returncode != 0 or not out.exists():
            emit({"type": "log", "message": f"Clip {i} failed: {proc.stderr[:200]}"})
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
    args = ap.parse_args()

    job = f"job-{uuid.uuid4().hex[:8]}"
    outdir = Path(args.out) / job
    outdir.mkdir(parents=True, exist_ok=True)
    emit({"type": "job", "id": job})

    try:
        emit({"type": "progress", "stage": "download", "label": "Starting", "pct": 2})
        source, _title = download(args.url, outdir)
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


if __name__ == "__main__":
    main()
