#!/usr/bin/env python3
"""Transcript-to-Animated-Video Generator — the whole pipeline, end to end.

Turn a plain transcript into a fully rendered 1080x1920 vertical Short with AI-generated
(or B-roll/gradient fallback) visuals, motion, a local voiceover, burned captions, and an
emotion-matched, auto-ducked music bed.

    python make_animated.py input/transcript.txt
    python make_animated.py input/transcript.txt --lang en --fps 30 --out output

Reuses the proven local building blocks already in this repo (Ollama client, Kokoro/Piper
TTS, Pexels B-roll, Pillow caption overlays, ffmpeg helpers). Emits newline-delimited JSON
progress — the same protocol as pipeline_web.py / make_short.py.
"""

from __future__ import annotations

import argparse
import shutil
import sys
import uuid
from pathlib import Path

# Ensure the repo root is importable whatever the cwd (so `import make_short` / `src.animated` work).
REPO = Path(__file__).resolve().parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

import audio_branding  # noqa: E402
import copy_style  # noqa: E402
import make_short  # noqa: E402  (proven TTS / listing / ffprobe helpers)
import thumbnail  # noqa: E402

from src.animated import (  # noqa: E402
    animation_engine,
    caption_generator,
    config,
    image_generator,
    music_engine,
    prompt_generator,
    renderer,
    scene_composer,
    scene_generator,
    storyboard_generator,
)
from src.animated.progress import emit, fail, log, progress  # noqa: E402


def _listing(narration: str, lang: str, fallback_title: str) -> dict:
    """Catchy title + one-line description + hashtags for the finished video (best effort)."""
    try:
        meta = make_short.derive_listing(narration, lang)
    except Exception:  # noqa: BLE001
        meta = {}
    title = (str(meta.get("title") or "").strip() or fallback_title)[:80]
    desc = str(meta.get("description") or "").strip() or title
    hashtags = make_short.finalize_hashtags(
        [str(t) for t in (meta.get("hashtags") or [])]
    )
    thumb_text = str(meta.get("thumb_text") or "").strip() or copy_style.thumb_text_from_title(title)
    return {"title": title, "description": desc, "hashtags": hashtags, "thumb_text": thumb_text}


def run(text: str, lang: str, out_root: Path, fps: int) -> None:
    config.FPS = fps
    job = f"anim-{uuid.uuid4().hex[:8]}"
    outdir = out_root / job
    outdir.mkdir(parents=True, exist_ok=True)
    emit({"type": "job", "id": job})

    text = (text or "").strip()
    if not text:
        fail("Transcript is empty.")

    # 1-2-3-4: analyse -> storyboard -> prompts -> images
    scenes = scene_generator.generate_scenes(text, outdir, lang)
    if not scenes:
        fail("Could not derive any scenes from the transcript.")
    storyboard_generator.storyboard(scenes, outdir)
    prompt_generator.generate_prompts(scenes, outdir)
    image_generator.generate_images(scenes, outdir)

    # Free the LLM's RAM before the memory-heavy voiceover + ffmpeg stages (important on 8GB M1).
    make_short._ollama_free()

    # 5: per-scene voiceover — the REAL scene duration comes from the synthesized audio.
    adir = outdir / "audio"
    adir.mkdir(parents=True, exist_ok=True)
    start = 0.0
    for i, sc in enumerate(scenes):
        progress(
            "voiceover",
            f"Voicing scene {sc.scene_id}/{len(scenes)}",
            46 + int(14 * i / len(scenes)),
        )
        wav = adir / f"scene_{sc.scene_id:03d}.wav"
        make_short.synth_voice(sc.narration, wav, lang)
        sc.voice = wav
        dur = make_short.audio_duration(wav)
        sc.duration = max(0.5, dur if dur > 0 else sc.duration)
        sc.start = round(start, 2)
        start += sc.duration

    # 6: motion  7: captions (written as SRT)  9: compose each scene
    caption_generator.write_srt(scenes, outdir / "captions" / "final.srt")
    for i, sc in enumerate(scenes):
        progress(
            "animate",
            f"Animating scene {sc.scene_id}/{len(scenes)}",
            62 + int(20 * i / len(scenes)),
        )
        animation_engine.build_scene_clip(sc, outdir, fps)
        scene_composer.compose_scene(sc, outdir, lang)

    # 10: merge  8: music bed over the whole thing
    final_path = outdir / "final_video.mp4"
    merged = renderer.merge(scenes, outdir, fps)
    final = music_engine.add_music(merged, scenes, final_path)
    if (
        final != final_path
    ):  # no music applied — promote the voice-only cut to final_video.mp4
        shutil.copyfile(merged, final_path)
        final = final_path
    # Brand-consistent intro sting (music bed is already handled by music_engine above).
    final = audio_branding.apply(final, outdir, music=False)

    # Listing + ready-to-post caption file.
    narration = " ".join(sc.narration for sc in scenes)
    meta = _listing(narration, lang, fallback_title=scenes[0].narration[:60])
    parts = [meta["title"]]
    if meta["description"] and meta["description"] != meta["title"]:
        parts.append(meta["description"])
    parts.append(" ".join(meta["hashtags"]))
    (outdir / "caption.txt").write_text("\n\n".join(parts) + "\n", encoding="utf-8")

    total = make_short.audio_duration(final)
    # Creator-style branded cover from the first scene image (a generated subject), else a video
    # frame — generated as a DOWNLOADABLE thumbnail only (the baked-in poster intro was removed
    # at the user's request), so the short no longer starts with the cover image.
    scene_png = outdir / "images" / f"scene_{scenes[0].scene_id:03d}.png"
    thumb_base = scene_png if scene_png.exists() else final
    thumb_url = None
    thumb = thumbnail.build(
        thumb_base, meta["thumb_text"], outdir / "thumb.jpg", lang, at=min(1.2, total * 0.3)
    )
    if thumb:
        thumb_url = f"/api/clips/{outdir.name}/{thumb.name}"
    emit(
        {
            "type": "clip",
            "index": 1,
            "title": meta["title"],
            "description": meta["description"],
            "file": final.name,
            "url": f"/api/clips/{outdir.name}/{final.name}",
            "thumbnail": thumb_url,
            "duration": round(total, 1),
            "hashtags": meta["hashtags"],
        }
    )
    emit({"type": "done", "count": 1})
    log(f"Wrote {final}")


def main() -> None:
    ap = argparse.ArgumentParser(description="Transcript -> animated 9:16 video.")
    ap.add_argument("transcript", nargs="?", help="path to a transcript .txt file")
    ap.add_argument(
        "--text", default="", help="transcript text inline (used by the web app)"
    )
    ap.add_argument(
        "--lang",
        default="en",
        choices=["en", "hi", "ar"],
        help="voice/caption language",
    )
    ap.add_argument(
        "--out", default="output", help="output root (a per-job subfolder is created)"
    )
    ap.add_argument(
        "--fps",
        type=int,
        default=config.FPS,
        help="frame rate (30 default; 60 = smoother, slower)",
    )
    ap.add_argument(
        "--source", default="cli", choices=["cli", "web"], help="caller (for tracking)"
    )
    args = ap.parse_args()

    text = args.text.strip()
    if not text and args.transcript:
        transcript_path = Path(args.transcript)
        if not transcript_path.exists():
            fail(f"Transcript not found: {transcript_path}")
        text = transcript_path.read_text(encoding="utf-8").strip()
    if not text:
        fail("Provide a transcript file path or --text.")

    try:
        run(text, args.lang, Path(args.out), args.fps)
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001
        fail(f"{type(exc).__name__}: {exc}")


if __name__ == "__main__":
    main()
