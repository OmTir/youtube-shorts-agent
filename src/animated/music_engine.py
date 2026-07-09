"""Step 8 — Background music engine.

Choose a track by the video's dominant scene emotion, loop/trim it to length, and mix it
UNDER the narration with automatic ducking (ffmpeg ``sidechaincompress`` keyed off the
voice, so music dips whenever someone is speaking).

Tracks are user-supplied, royalty-free files in ``music/<emotion>/`` (motivational, serious,
suspense, happy, educational). If no track is found the video is returned unchanged — the
pipeline never depends on music being present.

A single cohesive bed across the whole video (rather than restarting per scene) sounds far
better for a 30–60s Short; per-scene crossfaded music is a Phase 2/3 refinement.

Entry: ``add_music(video, scenes, out) -> Path``.
"""

from __future__ import annotations

import subprocess
from collections import Counter
from pathlib import Path

from . import config
from .progress import log, progress

_AUDIO_EXTS = (".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac", ".opus")


def dominant_emotion(scenes) -> str:
    if not scenes:
        return "educational"
    # Weight by scene duration so the mood matches where the video spends its time.
    tally: Counter[str] = Counter()
    for sc in scenes:
        tally[sc.emotion] += max(0.5, float(sc.duration))
    return tally.most_common(1)[0][0]


def pick_track(emotion: str) -> Path | None:
    """First audio file in music/<emotion>/, else any file directly in music/."""
    for folder in (config.MUSIC_DIR / emotion, config.MUSIC_DIR):
        if not folder.is_dir():
            continue
        tracks = sorted(p for p in folder.iterdir() if p.suffix.lower() in _AUDIO_EXTS)
        if tracks:
            return tracks[0]
    return None


def add_music(video: Path, scenes, out: Path) -> Path:
    """Overlay a ducked music bed. Returns `out` on success, or the original `video` if there
    is no track (or mixing fails)."""
    emotion = dominant_emotion(scenes)
    track = pick_track(emotion)
    if track is None:
        log(f"No {emotion} music track found — rendering without a music bed.")
        return video

    progress("music", f"Adding {emotion} music bed", 92)
    import make_short  # reuse ffprobe duration helper

    dur = make_short.audio_duration(video)
    if dur <= 0:
        return video

    # music looped forever, ducked under the voice, then mixed with the voice.
    fc = (
        f"[1:a]volume={config.MUSIC_VOLUME},aformat=sample_fmts=fltp:channel_layouts=stereo[m];"
        "[0:a]aformat=sample_fmts=fltp:channel_layouts=stereo[voice];"
        "[voice]asplit=2[vmix][vsc];"
        "[m][vsc]sidechaincompress=threshold=0.03:ratio=8:attack=15:release=300[mduck];"
        "[vmix][mduck]amix=inputs=2:duration=first:normalize=0,"
        "loudnorm=I=-15:TP=-1.5:LRA=11[aout]"
    )
    cmd = [
        "ffmpeg",
        "-nostdin",
        "-loglevel",
        "error",
        "-y",
        "-i",
        str(video),
        "-stream_loop",
        "-1",
        "-i",
        str(track),
        "-filter_complex",
        fc,
        "-map",
        "0:v",
        "-map",
        "[aout]",
        "-t",
        f"{dur:.3f}",
        "-c:v",
        "copy",
        "-c:a",
        "aac",
        "-b:a",
        "160k",
        "-movflags",
        "+faststart",
        str(out),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0 or not out.exists():
        log(f"Music mix failed ({proc.stderr[:160]}); keeping voice-only audio.")
        return video
    return out
