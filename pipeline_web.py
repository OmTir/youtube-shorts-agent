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
    {"type":"clip","index":int,"title":str,"description":str,"file":str,"url":str,
     "thumbnail":str|null,"duration":float,"hashtags":[str]}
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

import copy_style
import pipeline_db
import thumbnail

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
# Whisper model. "tiny" is fast on 8 GB CPU; bump to base/small for accuracy (or after a GPU upgrade).
WHISPER_MODEL = os.environ.get("WHISPER_MODEL", "tiny")


def ollama_generate(
    prompt: str, fmt: dict | str | None = None, temperature: float = 0.4
) -> str:
    """Call the local Ollama HTTP API. num_gpu=0 forces CPU — the Metal backend in this
    Ventura-compatible Ollama build (0.30.10) crashes (GGML_ASSERT(buf_dst), llama.cpp #17869).
    Pass `fmt` (a JSON schema) to force structured JSON output."""
    options: dict = {"temperature": temperature}
    if (
        os.environ.get("OLLAMA_CPU") == "1"
    ):  # GPU works on macOS 26+; set this only to force CPU
        options["num_gpu"] = 0
    body: dict = {
        "model": OLLAMA_MODEL,
        "prompt": prompt,
        "stream": False,
        "options": options,
    }
    if OLLAMA_MODEL.startswith("qwen3"):  # reasoning model — try to suppress thinking
        body["think"] = False
    if fmt is not None:
        body["format"] = fmt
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
        fail(
            f"Could not reach Ollama at {OLLAMA_HOST} ({exc}). Is `ollama serve` running?"
        )
    if data.get("error"):
        fail(f"Ollama error: {data['error']}")
    text = data.get("response", "")
    return re.sub(
        r"<think>.*?</think>", "", text, flags=re.DOTALL
    )  # strip any reasoning


@dataclass
class Seg:
    start: float
    end: float
    text: str


@dataclass
class Highlight:
    start: float
    end: float
    title: str
    hashtags: list[
        str
    ]  # content tags from the model (trending tags merged in at emit time)
    description: str = ""   # keyword-rich, search-friendly summary for the YouTube description
    thumb_text: str = ""    # 2-4 word ALL-CAPS hook rendered on the thumbnail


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

    base_opts = {
        "format": "bv*[height<=1080]+ba/b[height<=1080]/bv*+ba/b",
        "merge_output_format": "mp4",
        "outtmpl": str(outdir / "source.%(ext)s"),
        "progress_hooks": [hook],
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "retries": 5,
        "fragment_retries": 5,
        "concurrent_fragment_downloads": 1,
    }
    # YouTube sometimes 403s the default client's media URLs; retry with alternate clients.
    client_attempts = [None, ["android"], ["ios"], ["tv"]]
    last_error: Exception | None = None
    info = None
    for clients in client_attempts:
        opts = dict(base_opts)
        if clients:
            opts["extractor_args"] = {"youtube": {"player_client": clients}}
        try:
            with YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=True)
            last_error = None
            break
        except Exception as exc:  # noqa: BLE001 - try the next client on download failure
            last_error = exc
            for leftover in outdir.glob("source.*"):
                leftover.unlink(missing_ok=True)
    if last_error is not None and info is None:
        fail(f"DownloadError: {last_error}")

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

    emit(
        {"type": "progress", "stage": "transcribe", "label": "Loading model", "pct": 24}
    )
    model = WhisperModel(WHISPER_MODEL, device="cpu", compute_type="int8")
    # task="translate" => output is always English subtitles, whatever the source language.
    segments, info = model.transcribe(
        str(video), word_timestamps=True, task="translate"
    )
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
    emit(
        {
            "type": "progress",
            "stage": "transcribe",
            "label": "Transcription complete",
            "pct": 55,
        }
    )
    return segs


# --------------------------------------------------------------------------- #
# Stage 3 — highlight selection (local LLM)
# --------------------------------------------------------------------------- #
PROMPT_TEMPLATE = """You are a viral short-form video editor. You are given a timestamped transcript \
(times in seconds) of a video. Pick the {max_clips} most engaging, self-contained moments to turn into \
short vertical clips — strong hooks, complete thoughts, ideally 20-60 seconds each.

For EACH clip provide:
- start, end: times (seconds) taken from the transcript; end greater than start; do not overlap clips.
- title: {title_guidance}
- description: {description_guidance}
- hashtags: {hashtag_guidance}
- thumb_text: {thumb_text_guidance}

Return JSON only, matching this shape:
{{"clips": [{{"start": <number>, "end": <number>, "title": "<title>", "description": "<description>", \
"hashtags": ["tag1","tag2"], "thumb_text": "<hook>"}}]}}

Transcript:
{transcript}
""".replace("{title_guidance}", copy_style.TITLE_GUIDANCE).replace(
    "{description_guidance}", copy_style.DESCRIPTION_GUIDANCE
).replace("{hashtag_guidance}", copy_style.HASHTAG_GUIDANCE).replace(
    "{thumb_text_guidance}", copy_style.THUMB_TEXT_GUIDANCE
)

CLIPS_SCHEMA = {
    "type": "object",
    "properties": {
        "clips": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "start": {"type": "number"},
                    "end": {"type": "number"},
                    "title": {"type": "string"},
                    "description": {"type": "string"},
                    "hashtags": {"type": "array", "items": {"type": "string"}},
                    "thumb_text": {"type": "string"},
                },
                "required": ["start", "end", "title", "hashtags"],
            },
        }
    },
    "required": ["clips"],
}

# A couple of evergreen, searchable Shorts tags appended to the model's content tags. Kept small on
# purpose — a few relevant hashtags outperform a spammy pile (and YouTube ignores excess ones).
TRENDING_HASHTAGS = [
    "Shorts",
    "YouTubeShorts",
]


def normalize_hashtags(tags: list[str]) -> list[str]:
    """Clean to '#word' form: strip '#', drop non-alphanumerics, dedupe (case-insensitive)."""
    out: list[str] = []
    seen: set[str] = set()
    for raw in tags:
        word = re.sub(r"[^0-9A-Za-z]", "", str(raw).lstrip("#"))
        if not word:
            continue
        key = word.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(f"#{word}")
    return out


def finalize_hashtags(content_tags: list[str], limit: int = 6) -> list[str]:
    """Content tags first, then a couple of evergreen tags, normalized and deduped.

    Capped low (6) on purpose: a few relevant, searchable hashtags read as intentional and rank
    better than an overused pile.
    """
    return normalize_hashtags([*content_tags, *TRENDING_HASHTAGS])[:limit]


_START_RE = re.compile(
    r"start\b[\s:=]*([0-9]+(?::[0-9]{1,2}){0,2}(?:\.[0-9]+)?)", re.IGNORECASE
)
_END_RE = re.compile(
    r"end\b[\s:=]*([0-9]+(?::[0-9]{1,2}){0,2}(?:\.[0-9]+)?)", re.IGNORECASE
)
_TITLE_RE = re.compile(r"title\b[\s:=]*(.+)", re.IGNORECASE)


def parse_clips(text: str) -> list[Highlight]:
    """Tolerant parser: split on each 'START', then pull end/title from that block."""
    clips: list[Highlight] = []
    blocks = re.split(r"(?i)(?=start\b[\s:=])", text)
    for block in blocks:
        sm, em = _START_RE.search(block), _END_RE.search(block)
        if not sm or not em:
            continue
        start, end = parse_time(sm.group(1)), parse_time(em.group(1))
        if start is None or end is None or end <= start:
            continue
        tm = _TITLE_RE.search(block)
        title = (
            tm.group(1).strip().strip("*\"'`").splitlines()[0][:80] if tm else "Clip"
        ) or "Clip"
        clips.append(Highlight(start, end, title, []))
    return clips


def parse_json_clips(text: str) -> list[Highlight]:
    """Parse a JSON object/array of clips (preferred path with schema-enforced output)."""
    try:
        data = json.loads(text)
    except (json.JSONDecodeError, TypeError):
        m = re.search(r"\{.*\}", text, re.DOTALL)
        if not m:
            return []
        try:
            data = json.loads(m.group(0))
        except json.JSONDecodeError:
            return []
    items = data.get("clips") if isinstance(data, dict) else data
    clips: list[Highlight] = []
    for it in items or []:
        try:
            start, end = float(it["start"]), float(it["end"])
        except (KeyError, TypeError, ValueError):
            continue
        title = (str(it.get("title", "Clip")).strip()[:80]) or "Clip"
        raw_tags = it.get("hashtags") or []
        tags = [str(t) for t in raw_tags] if isinstance(raw_tags, list) else []
        description = str(it.get("description") or "").strip()
        thumb_text = str(it.get("thumb_text") or "").strip() or copy_style.thumb_text_from_title(title)
        if end > start:
            clips.append(Highlight(start, end, title, tags, description, thumb_text))
    return clips


# Real short-form clip bounds. The local LLM is unreliable about length, so we enforce these
# ourselves: drop/cap model picks against them and top up to the requested count if it under-delivers.
MIN_LEN = 15.0
MAX_LEN = 60.0
TARGET_LEN = 35.0


def _overlaps(a: Highlight, others: list[Highlight]) -> bool:
    return any(a.start < o.end and o.start < a.end for o in others)


def _title_from_segs(segs: list[Seg], start: float, end: float) -> str:
    """First few spoken words inside [start, end] → a short title."""
    text = " ".join(s.text for s in segs if s.start < end and s.end > start and s.text)
    return " ".join(text.split()[:7])[:80] or "Highlight"


def spread_windows(
    segs: list[Seg], max_clips: int, win: float = TARGET_LEN
) -> list[Highlight]:
    """Evenly-spaced ~win-second windows across the whole transcript, titled from the speech in each.

    Used both as the last-resort fallback and to top up when the model returns too few real clips,
    so a long video reliably yields `max_clips` spread-out highlights rather than one tiny clip."""
    if not segs:
        return []
    vid_end = segs[-1].end
    win = min(win, vid_end)
    if vid_end <= 3 or win <= 0:
        return []
    count = max(1, min(max_clips, int(vid_end // max(MIN_LEN, 1))))
    span = max(0.0, vid_end - win)
    clips: list[Highlight] = []
    for i in range(count):
        start = (span * i / (count - 1)) if count > 1 else 0.0
        end = min(start + win, vid_end)
        if end - start >= MIN_LEN:
            clips.append(
                Highlight(
                    round(start, 2),
                    round(end, 2),
                    _title_from_segs(segs, start, end),
                    [],
                )
            )
    return clips


def heuristic_clips(segs: list[Seg], max_clips: int) -> list[Highlight]:
    """Fallback when the LLM output is unusable: evenly-spread transcript windows."""
    return spread_windows(segs, max_clips)


def select_highlights(segs: list[Seg], max_clips: int) -> list[Highlight]:
    emit(
        {
            "type": "progress",
            "stage": "highlights",
            "label": f"Analyzing transcript ({OLLAMA_MODEL})",
            "pct": 58,
        }
    )
    transcript = "\n".join(f"{s.start:.1f}-{s.end:.1f}: {s.text}" for s in segs)
    prompt = PROMPT_TEMPLATE.format(max_clips=max_clips, transcript=transcript)

    # Schema-enforced JSON output is the reliable path; fall back to tolerant text parsing.
    response = ollama_generate(prompt, fmt=CLIPS_SCHEMA, temperature=0.2)
    raw = parse_json_clips(response) or parse_clips(response)

    # The local LLM is unreliable about clip length (it tends to echo single transcript lines as
    # sub-second "clips"). Validate every pick against real bounds BEFORE truncating: clamp to the
    # video, cap over-long clips, drop anything shorter than MIN_LEN or overlapping a kept clip.
    vid_end = segs[-1].end if segs else 0.0
    clips: list[Highlight] = []
    for h in raw:
        h.start = max(0.0, h.start)
        h.end = min(h.end, vid_end)
        if h.end - h.start > MAX_LEN:
            h.end = h.start + MAX_LEN
        if h.end - h.start >= MIN_LEN and not _overlaps(h, clips):
            clips.append(h)
        if len(clips) >= max_clips:
            break

    # If the model under-delivered, top up with evenly-spread windows so the user gets the count
    # they asked for (this is the common path on weak local models — see diag in commit message).
    if len(clips) < max_clips:
        for w in spread_windows(segs, max_clips):
            if len(clips) >= max_clips:
                break
            if not _overlaps(w, clips):
                clips.append(w)
        if len(clips) < max_clips:
            emit(
                {
                    "type": "log",
                    "message": f"Model picked {len(clips)} usable clip(s); filled the rest automatically.",
                }
            )

    clips.sort(key=lambda h: h.start)
    clips = clips[:max_clips]
    if not clips:
        fail("Could not determine any clips from the transcript.")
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
        "ffmpeg",
        "-nostdin",
        "-loglevel",
        "error",
        "-y",
        "-ss",
        f"{start:.3f}",
        "-i",
        str(source.resolve()),
        "-t",
        f"{dur:.3f}",
        "-vf",
        vf,
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "23",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        "-movflags",
        "+faststart",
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


def render_overlays(
    source: Path, start: float, dur: float, overlays: list, out: Path, cwd: Path
) -> bool:
    """Composite a prebuilt list of PNG Overlays (headline + captions) with ffmpeg's overlay filter."""
    if not overlays:
        return False

    cmd = [
        "ffmpeg",
        "-nostdin",
        "-loglevel",
        "error",
        "-y",
        "-ss",
        f"{start:.3f}",
        "-t",
        f"{dur:.3f}",
        "-i",
        str(source.resolve()),
    ]
    for ov in overlays:
        cmd += ["-loop", "1", "-i", ov.name]

    fc = f"[0:v]{BASE_VF}[v0];"
    prev = "v0"
    for idx, ov in enumerate(overlays, start=1):
        nxt = f"v{idx}"
        # Exclusive end (lt) so neighbouring captions never overlap at the shared boundary frame.
        fc += (
            f"[{prev}][{idx}:v]overlay=0:{ov.y}:"
            f"enable='gte(t,{ov.start:.2f})*lt(t,{ov.end:.2f})'[{nxt}];"
        )
        prev = nxt
    fc = fc.rstrip(";")

    cmd += [
        "-filter_complex",
        fc,
        "-map",
        f"[{prev}]",
        "-map",
        "0:a?",
        "-t",
        f"{dur:.3f}",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "23",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        "-movflags",
        "+faststart",
        out.name,
    ]
    proc = subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True)
    return proc.returncode == 0 and out.exists()


def render(
    source: Path,
    segs: list[Seg],
    clips: list[Highlight],
    outdir: Path,
    headline: bool = True,
) -> int:
    n = len(clips)
    made = 0
    overlay_ok = (
        overlay_captions_available()
    )  # Pillow present → can render PNG overlays
    caps_mode = (
        "overlay" if overlay_ok else ("libass" if captions_supported() else "none")
    )

    for i, h in enumerate(clips, start=1):
        start, end, title = h.start, h.end, h.title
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

        ok = False
        if overlay_ok:
            # Build PNG overlays: catchy headline on top + timed captions at bottom.
            from captions_overlay import build_caption_overlays, build_headline_overlay

            overlays = []
            if headline:
                hl = build_headline_overlay(title, outdir, f"clip-{i}", dur)
                if hl:
                    overlays.append(hl)
            if caps_mode == "overlay" and lines:
                overlays += build_caption_overlays(lines, outdir, f"clip-{i}")
            if overlays:
                ok = render_overlays(source, start, dur, overlays, out, outdir)
        elif caps_mode == "libass" and lines:
            srt_path = outdir / f"clip-{i}.srt"
            if write_clip_srt(segs, start, end, srt_path):
                vf = (
                    f"{BASE_VF},subtitles={srt_path.name}:force_style='{CAPTION_STYLE}'"
                )
                proc = run_ffmpeg(source, start, dur, vf, out, outdir)
                ok = proc.returncode == 0 and out.exists()

        if not ok:
            proc = run_ffmpeg(source, start, dur, BASE_VF, out, outdir)
            ok = proc.returncode == 0 and out.exists()

        if not ok:
            emit(
                {
                    "type": "log",
                    "message": f"Clip {i} failed to render: {proc.stderr[:200]}",
                }
            )
            continue

        made += 1
        # Creator-style branded cover: a frame from the middle of THIS clip + a bold hook, baked
        # in as the opening frame so it becomes the thumbnail without channel verification.
        thumb_url = None
        clip_dur = end - start
        thumb_text = h.thumb_text or copy_style.thumb_text_from_title(title)
        thumb = thumbnail.build(source, thumb_text, outdir / f"thumb-{i}.jpg", at=(start + end) / 2)
        if thumb:
            thumbnail.prepend_poster(out, thumb, outdir)
            clip_dur = probe_duration(out) or clip_dur
            thumb_url = f"/api/clips/{outdir.name}/{thumb.name}"
        emit(
            {
                "type": "clip",
                "index": i,
                "title": title,
                "description": h.description,
                "file": out.name,
                "url": f"/api/clips/{outdir.name}/{out.name}",
                "thumbnail": thumb_url,
                "duration": round(clip_dur, 1),
                "hashtags": finalize_hashtags(h.hashtags),
            }
        )
    return made


def probe_duration(path: Path) -> float:
    """Return the media duration in seconds via ffprobe (0.0 if unknown)."""
    proc = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=nokey=1:noprint_wrappers=1",
            str(path),
        ],
        capture_output=True,
        text=True,
    )
    try:
        return float(proc.stdout.strip())
    except ValueError:
        return 0.0


def time_segment_clips(
    duration: float, max_clips: int, target: float = 35.0
) -> list[Highlight]:
    """Transcript-free segmentation: evenly spaced ~target-second windows across the video."""
    if duration <= 3:
        return []
    seg = min(target, duration)
    count = max(1, min(max_clips, int(duration // seg)))
    clips: list[Highlight] = []
    for i in range(count):
        start = i * (duration / count)
        end = min(start + seg, duration)
        if end - start >= 3:
            clips.append(Highlight(round(start, 2), round(end, 2), f"Clip {i + 1}", []))
    return clips


def main() -> None:
    ap = argparse.ArgumentParser(
        description="Web pipeline orchestrator (emits JSON progress)."
    )
    ap.add_argument("url")
    ap.add_argument("--max-clips", type=int, default=5)
    ap.add_argument("--out", default="output")
    ap.add_argument("--source", default="cli", choices=["cli", "web"])
    ap.add_argument(
        "--transcript",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="transcribe for captions + AI highlight selection (use --no-transcript for fast plain clips)",
    )
    ap.add_argument(
        "--headline",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="burn the catchy title as a big hook headline on top of each clip",
    )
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

        if args.transcript:
            segs = transcribe(source)
            if not segs:
                fail("Transcription produced no text.")
            clips = select_highlights(segs, args.max_clips)
        else:
            # Transcript disabled: skip transcribe + captions, segment evenly by time.
            emit(
                {
                    "type": "progress",
                    "stage": "highlights",
                    "label": "Segmenting video (no transcript)",
                    "pct": 60,
                }
            )
            clips = time_segment_clips(probe_duration(source), args.max_clips)
            if not clips:
                fail("Could not segment the video into clips.")
            emit(
                {
                    "type": "progress",
                    "stage": "highlights",
                    "label": f"Prepared {len(clips)} clip(s)",
                    "pct": 64,
                }
            )
            segs = []

        made = render(source, segs, clips, outdir, headline=args.headline)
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
