#!/usr/bin/env python3
"""Full-length 16:9 video from lyrics + a supplied audio track.

The third pipeline in this repo. Unlike `make_short.py` (short, vertical, synthesized voice)
and `make_animated.py` (transcript -> vertical animated Short), this one takes an audio file
you already have — a chant, a bhajan, a narration, a Suno export — plus its lyrics, and
builds a full-length **1920x1080** video around it: generated stills with slow Ken Burns
motion, and the lyrics burned in, timed by an even split across the track.

    python make_fullvideo.py lyrics.txt --audio input/uploads/chant.mp3 --lang hi
    python make_fullvideo.py --lyrics-text "..." --audio chant.mp3 --lead 8 --theme "Lord Hanuman"

The audio is muxed in untouched — it is the master clock, so the video is always exactly as
long as the track. Emits the same newline-delimited JSON progress protocol as the other
entry scripts, so the web UI streams it without changes.
"""

from __future__ import annotations

import argparse
import math
import re
import subprocess
import sys
import uuid
from pathlib import Path

# Ensure the repo root is importable whatever the cwd.
REPO = Path(__file__).resolve().parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

import captions_overlay as cap  # noqa: E402
import copy_style  # noqa: E402
import make_short  # noqa: E402  (proven ffprobe / Pexels / env helpers)
import thumbnail  # noqa: E402

from src.animated import config, image_generator  # noqa: E402
from src.animated.progress import emit, fail, log, progress  # noqa: E402

# --- Output geometry (YouTube long-form, 16:9) ------------------------------ #
VIDEO_W = 1920
VIDEO_H = 1080
THUMB_SIZE = (1280, 720)

# Lyrics sit lower-centre, clear of YouTube's progress bar.
CAPTION_FONT_SIZE = 64
CAPTION_BOTTOM_MARGIN = 130

# One background still per this many seconds of audio, clamped to the range below. A 9-minute
# chant therefore gets ~12 stills — enough variety without a 40-image generation queue.
SECONDS_PER_IMAGE = 45.0
MIN_IMAGES = 3
MAX_IMAGES = 14

# Ken Burns moves, cycled so consecutive backgrounds never repeat the same motion.
_MOVES = (
    "ken_burns_in",
    "pan_right",
    "ken_burns_out",
    "pan_left",
    "tilt_down",
    "tilt_up",
)

_TAG_RE = re.compile(r"^\s*[\[(](.+?)[\])]\s*$")  # [Intro], [Chorus: loud], (Verse 1)


# --------------------------------------------------------------------------- #
# Lyrics -> timed cards (pure functions — unit tested in tests/test_fullvideo.py)
# --------------------------------------------------------------------------- #
def parse_verses(text: str, lines_per_card: int = 2) -> list[str]:
    """Split lyrics into the blocks that will appear on screen, one block per card.

    Structure tags on their own line (``[Chorus]``, ``(Verse 1)``) are dropped — they are
    directions for a music generator, not lyrics. Blank lines are hard card boundaries, so a
    couplet never merges with the next stanza; within a stanza, lines are grouped
    `lines_per_card` at a time.
    """
    per = max(1, lines_per_card)
    cards: list[str] = []
    block: list[str] = []

    def flush() -> None:
        for i in range(0, len(block), per):
            cards.append("\n".join(block[i : i + per]))
        block.clear()

    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line:
            flush()
            continue
        if _TAG_RE.match(line):
            flush()  # a tag also ends the current stanza
            continue
        block.append(line)
    flush()
    return cards


def plan_timings(
    cards: list[str], duration: float, lead: float = 0.0, tail: float = 0.0
) -> list[tuple[str, float, float]]:
    """Spread `cards` evenly across the audio, after `lead` seconds and before the last
    `tail` seconds. Returns (text, start, end) triples in seconds from the video start.

    Even splitting is deliberate: a steady-tempo chant lands close, it needs no extra
    dependency, and it is fully deterministic — nudge the whole block with `lead`.
    """
    if not cards or duration <= 0:
        return []
    lead = max(0.0, min(lead, duration))
    tail = max(0.0, min(tail, duration - lead))
    window = duration - lead - tail
    if window <= 0:
        window, lead, tail = duration, 0.0, 0.0
    per = window / len(cards)
    out: list[tuple[str, float, float]] = []
    for i, text in enumerate(cards):
        start = lead + i * per
        out.append((text, round(start, 3), round(start + per, 3)))
    return out


def clean_hashtags(tags: list[str], limit: int = 8) -> list[str]:
    """Normalize to `#tag`, dedupe, cap.

    Deliberately NOT `make_short.finalize_hashtags` — that appends #Shorts/#YouTubeShorts,
    which are wrong on a 16:9 long-form upload. Only what the user actually asked for.
    """
    out: list[str] = []
    seen: set[str] = set()
    for raw in tags:
        tag = "".join(ch for ch in str(raw).strip() if ch.isalnum() or ch in "_#")
        tag = "#" + tag.lstrip("#")
        if len(tag) < 2 or tag.lower() in seen:
            continue
        seen.add(tag.lower())
        out.append(tag)
    return out[:limit]


def image_count(duration: float) -> int:
    """How many background stills to generate for a track of `duration` seconds."""
    n = math.ceil(duration / SECONDS_PER_IMAGE) if duration > 0 else MIN_IMAGES
    return max(MIN_IMAGES, min(MAX_IMAGES, n))


def image_prompts(theme: str, n: int) -> list[str]:
    """`n` varied prompts around one theme, so backgrounds differ without an LLM call."""
    theme = (theme or "peaceful devotional scene").strip()
    angles = [
        "wide establishing shot, golden sunrise light",
        "close portrait, warm glowing rim light",
        "temple interior, oil lamps and incense smoke",
        "mountain landscape at dawn, soft mist",
        "night sky full of stars, calm and vast",
        "river bank at sunset, reflections on water",
        "flowers and offerings, shallow depth of field",
        "dramatic sky, sun rays through clouds",
    ]
    return [f"{theme}, {angles[i % len(angles)]}" for i in range(n)]


# --------------------------------------------------------------------------- #
# Media
# --------------------------------------------------------------------------- #
def _pexels_landscape(query: str, dest: Path, used: set[str] | None = None) -> bool:
    """Landscape stock still. `image_generator._pexels_still` is hardcoded to portrait.

    `used` collects the photo URLs already taken, so a long video doesn't show the same
    stock image half a dozen times — different prompts often rank the same photo first.
    """
    import urllib.parse

    used = used if used is not None else set()
    try:
        if not make_short.PEXELS_API_KEY or not make_short._is_english_query(query):
            return False
        data = make_short._pexels_get(
            "v1/search?per_page=20&orientation=landscape&query="
            + urllib.parse.quote(query)
        )
        for photo in data.get("photos") or []:
            src = photo.get("src", {})
            link = src.get("large2x") or src.get("original") or src.get("landscape")
            if not link or link in used:
                continue
            try:
                make_short._download(link, dest)
            except Exception:  # noqa: BLE001
                continue
            if dest.exists() and dest.stat().st_size > 1000:
                used.add(link)
                return True
    except Exception as exc:  # noqa: BLE001
        log(f"Pexels still failed: {exc}")
    return False


def build_images(prompts: list[str], outdir: Path) -> list[Path]:
    """One landscape still per prompt: ComfyUI -> Pexels -> gradient, same as the other modes."""
    imgdir = outdir / "images"
    imgdir.mkdir(parents=True, exist_ok=True)
    use_comfy = image_generator.comfyui_available()
    log(
        f"ComfyUI reachable — generating {len(prompts)} AI stills ({config.COMFYUI_MODEL})."
        if use_comfy
        else "ComfyUI not reachable — using stock photo / gradient backgrounds."
    )

    paths: list[Path] = []
    used: set[str] = set()  # stock photos already taken — keeps backgrounds varied
    for idx, prompt in enumerate(prompts):
        progress(
            "images",
            f"Background {idx + 1}/{len(prompts)}",
            10 + int(30 * idx / len(prompts)),
        )
        dest = imgdir / f"bg_{idx:03d}.png"
        made = False
        if use_comfy:
            styled = f"{config.COMFYUI_STYLE}{prompt}"
            for attempt in range(config.RETRY_ATTEMPTS):
                if image_generator._comfyui_generate(
                    styled, idx * 1000 + 7 + attempt, dest
                ):
                    made = True
                    break
        if not made:
            made = _pexels_landscape(prompt, dest, used)
        if not made:
            image_generator._gradient_still(idx, dest)
        paths.append(dest)
    progress("images", "Backgrounds ready", 40)
    return paths


def _zoompan(move: str, frames: int, fps: int) -> str:
    """Slow Ken Burns for a long video — gentler than the Shorts pacing, which would be
    dizzying held for 45 seconds."""
    f = max(1, frames)
    denom = max(1, f - 1)
    zmax = 1.08
    rate = (zmax - 1.0) / f
    cx, cy = "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"
    if move == "ken_burns_out":
        z, x, y = f"max({zmax:.4f}-{rate:.7f}*on,1.0)", cx, cy
    elif move == "pan_right":
        z, x, y = "1.06", f"(iw-iw/zoom)*on/{denom}", cy
    elif move == "pan_left":
        z, x, y = "1.06", f"(iw-iw/zoom)*(1-on/{denom})", cy
    elif move == "tilt_down":
        z, x, y = "1.06", cx, f"(ih-ih/zoom)*on/{denom}"
    elif move == "tilt_up":
        z, x, y = "1.06", cx, f"(ih-ih/zoom)*(1-on/{denom})"
    else:  # ken_burns_in
        z, x, y = f"min(zoom+{rate:.7f},{zmax:.4f})", cx, cy
    return f"zoompan=z='{z}':x='{x}':y='{y}':d={f}:s={VIDEO_W}x{VIDEO_H}:fps={fps}"


def build_segment(image: Path, dur: float, move: str, dest: Path, fps: int) -> Path:
    """Render one still into a silent `dur`-second motion segment at 1920x1080."""
    pre = (
        f"scale={VIDEO_W}:{VIDEO_H}:force_original_aspect_ratio=increase,"
        f"crop={VIDEO_W}:{VIDEO_H},setsar=1"
    )
    frames = int(round(dur * fps))
    base = [
        "ffmpeg",
        "-nostdin",
        "-loglevel",
        "error",
        "-y",
        "-loop",
        "1",
        "-i",
        str(image),
    ]
    tail = [
        "-r",
        str(fps),
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "23",
        "-pix_fmt",
        "yuv420p",
        str(dest),
    ]
    cmd = (
        base
        + ["-t", f"{dur:.3f}", "-vf", f"{pre},{_zoompan(move, frames, fps)},setsar=1"]
        + tail
    )
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0 or not dest.exists():
        # Static fallback — a broken zoompan must never kill the render.
        log(
            f"Motion failed for {image.name} ({proc.stderr[:160]}); using a static segment."
        )
        subprocess.run(base + ["-t", f"{dur:.3f}", "-vf", pre] + tail, check=True)
    return dest


def build_background(
    images: list[Path], duration: float, outdir: Path, fps: int
) -> Path:
    """Concatenate one Ken Burns segment per still into a silent full-length background."""
    vdir = outdir / "videos"
    vdir.mkdir(parents=True, exist_ok=True)
    per = duration / len(images)
    segments: list[Path] = []
    for idx, img in enumerate(images):
        progress(
            "motion",
            f"Animating background {idx + 1}/{len(images)}",
            42 + int(28 * idx / len(images)),
        )
        seg = vdir / f"seg_{idx:03d}.mp4"
        segments.append(build_segment(img, per, _MOVES[idx % len(_MOVES)], seg, fps))

    listing = vdir / "segments.txt"
    listing.write_text(
        "".join(f"file '{s.name}'\n" for s in segments), encoding="utf-8"
    )
    bg = vdir / "background.mp4"
    proc = subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            listing.name,
            "-c",
            "copy",
            bg.name,
        ],
        cwd=str(vdir),
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0 or not bg.exists():
        fail(f"Background concat failed: {proc.stderr[:300]}")
    return bg


def compose(
    bg: Path, audio: Path, lines, duration: float, outdir: Path, lang: str
) -> Path:
    """Burn the lyric cards over the background and mux the original audio in untouched."""
    progress("render", "Burning in the lyrics", 72)
    overlays = list(
        cap.build_caption_overlays(
            lines,
            outdir,
            "full",
            lang,
            pos="bottom",
            frame=(VIDEO_W, VIDEO_H),
            font_size=CAPTION_FONT_SIZE,
            bottom_margin=CAPTION_BOTTOM_MARGIN,
        )
    )

    # ffmpeg runs in `outdir` so the overlay PNGs resolve by bare name; the background lives a
    # level down in videos/ and the audio is outside the job dir, so both go in absolute.
    out = outdir / "final_video.mp4"
    cmd = [
        "ffmpeg",
        "-nostdin",
        "-loglevel",
        "error",
        "-y",
        "-i",
        str(bg.resolve()),
        "-i",
        str(audio.resolve()),
    ]
    for ov in overlays:
        cmd += ["-loop", "1", "-i", ov.name]

    # A gentle grade + vignette so white lyrics stay readable over bright artwork.
    fc = (
        f"[0:v]scale={VIDEO_W}:{VIDEO_H},setsar=1,"
        "eq=brightness=-0.04:contrast=1.05:saturation=1.12,vignette=PI/5[v0];"
    )
    prev = "v0"
    for idx, ov in enumerate(overlays, start=2):  # 0=bg, 1=audio, 2..=overlay pngs
        nxt = f"v{idx}"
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
        "1:a",
        "-t",
        f"{duration:.2f}",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "22",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-movflags",
        "+faststart",
        out.name,
    ]
    progress("render", "Rendering the full video (this takes a while)", 78)
    proc = subprocess.run(cmd, cwd=str(outdir), capture_output=True, text=True)
    if proc.returncode != 0 or not out.exists():
        fail(f"Compose failed: {proc.stderr[:300]}")
    return out


# --------------------------------------------------------------------------- #
# Orchestration
# --------------------------------------------------------------------------- #
def run(
    lyrics: str,
    audio: Path,
    *,
    title: str,
    lang: str,
    theme: str,
    lead: float,
    tail: float,
    lines_per_card: int,
    hashtags: list[str],
    out_root: Path,
    fps: int,
) -> None:
    # The animated pipeline's helpers read geometry from config at call time — point them
    # at a landscape frame so stills and gradients come out 16:9.
    config.VIDEO_W, config.VIDEO_H = VIDEO_W, VIDEO_H
    config.COMFYUI_W, config.COMFYUI_H = 768, 512
    config.FPS = fps

    job = f"full-{uuid.uuid4().hex[:8]}"
    outdir = out_root / job
    outdir.mkdir(parents=True, exist_ok=True)
    emit({"type": "job", "id": job})

    if not audio.exists():
        fail(f"Audio file not found: {audio}")
    duration = make_short.audio_duration(audio)
    if duration <= 0:
        fail(f"Could not read a duration from {audio.name} — is it a valid audio file?")
    progress("audio", f"Track is {duration / 60:.1f} min", 5)

    cards = parse_verses(lyrics, lines_per_card)
    if not cards:
        fail("No lyrics found — paste the verses, not just structure tags.")
    lines = plan_timings(cards, duration, lead, tail)
    log(
        f"{len(cards)} lyric cards over {duration:.1f}s ({lines[0][2] - lines[0][1]:.1f}s each)."
    )

    images = build_images(image_prompts(theme, image_count(duration)), outdir)
    bg = build_background(images, duration, outdir, fps)
    final = compose(bg, audio, lines, duration, outdir, lang)

    # Listing: the caller supplies the title (devotional/music titles are not the LLM's
    # viral-hook style), so keep this deterministic.
    title = (title or cards[0].splitlines()[0])[:100]
    hashtags = clean_hashtags(hashtags)
    parts = [title]
    if hashtags:
        parts.append(" ".join(hashtags))
    (outdir / "caption.txt").write_text("\n\n".join(parts) + "\n", encoding="utf-8")

    progress("thumbnail", "Building the cover", 96)
    thumb = thumbnail.build(
        images[0] if images else final,
        copy_style.thumb_text_from_title(title),
        outdir / "thumb.jpg",
        lang,
        at=min(2.0, duration * 0.1),
        size=THUMB_SIZE,
    )

    emit(
        {
            "type": "clip",
            "index": 1,
            "title": title,
            "description": title,
            "file": final.name,
            "url": f"/api/clips/{outdir.name}/{final.name}",
            "thumbnail": f"/api/clips/{outdir.name}/{thumb.name}" if thumb else None,
            "duration": round(duration, 1),
            "hashtags": hashtags,
        }
    )
    emit({"type": "done", "count": 1})
    log(f"Wrote {final}")


def main() -> None:
    ap = argparse.ArgumentParser(
        description="Lyrics + an audio track -> a full-length 1920x1080 video."
    )
    ap.add_argument("lyrics", nargs="?", help="path to a lyrics .txt file")
    ap.add_argument(
        "--lyrics-text", default="", help="lyrics inline (used by the web app)"
    )
    ap.add_argument(
        "--audio", required=True, help="the audio track to build the video around"
    )
    ap.add_argument(
        "--title", default="", help="video title (blank = first lyric line)"
    )
    ap.add_argument(
        "--lang", default="hi", choices=["en", "hi", "ar"], help="lyrics script"
    )
    ap.add_argument(
        "--theme",
        default="peaceful devotional scene",
        help="what the background stills should show",
    )
    ap.add_argument(
        "--lead",
        type=float,
        default=0.0,
        help="seconds of intro before the first lyric",
    )
    ap.add_argument(
        "--tail", type=float, default=0.0, help="seconds of outro after the last lyric"
    )
    ap.add_argument(
        "--lines-per-card",
        type=int,
        default=2,
        help="lyric lines shown together (default 2)",
    )
    ap.add_argument(
        "--hashtags", default="", help="comma-separated hashtags for caption.txt"
    )
    ap.add_argument(
        "--out", default="output", help="output root (a per-job subfolder is created)"
    )
    ap.add_argument(
        "--fps",
        type=int,
        default=24,
        help="frame rate (24 default — a still-based "
        "video needs no more, and it halves render time)",
    )
    ap.add_argument(
        "--source", default="cli", choices=["cli", "web"], help="caller (for tracking)"
    )
    args = ap.parse_args()

    text = args.lyrics_text.strip()
    if not text and args.lyrics:
        path = Path(args.lyrics)
        if not path.exists():
            fail(f"Lyrics file not found: {path}")
        text = path.read_text(encoding="utf-8").strip()
    if not text:
        fail("Provide a lyrics file path or --lyrics-text.")

    tags = [t.strip() for t in args.hashtags.split(",") if t.strip()]
    try:
        run(
            text,
            Path(args.audio),
            title=args.title.strip(),
            lang=args.lang,
            theme=args.theme,
            lead=args.lead,
            tail=args.tail,
            lines_per_card=args.lines_per_card,
            hashtags=tags,
            out_root=Path(args.out),
            fps=args.fps,
        )
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001
        fail(f"{type(exc).__name__}: {exc}")


if __name__ == "__main__":
    main()
