"""Optional, brand-consistent audio: a ducked music bed and a one-shot intro sting.

Both are gated on user-supplied, royalty-free files:
    music/<mood>/…   → a background bed, ducked under the voice
    sfx/intro.*      → a short sting mixed in at t=0 (a recognizable, branded open)

With no files present these are NO-OPS that return the input video unchanged — the pipeline never
depends on audio being installed, and output stays identical until you add tracks. ffmpeg is
invoked with explicit, logged arg lists (project convention).
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import brand


def _first_audio(folder: Path) -> Path | None:
    if not folder.is_dir():
        return None
    files = sorted(
        p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in brand.AUDIO_EXTS
    )
    return files[0] if files else None


def pick_music(mood: str | None = None) -> Path | None:
    """A track from music/<mood>/, else music/default/, else any track under music/."""
    for folder in ([brand.MUSIC_DIR / mood] if mood else []) + [
        brand.MUSIC_DIR / "default",
        brand.MUSIC_DIR,
    ]:
        track = _first_audio(folder)
        if track:
            return track
    if brand.MUSIC_DIR.is_dir():  # last resort: first track in any subfolder
        for sub in sorted(p for p in brand.MUSIC_DIR.iterdir() if p.is_dir()):
            track = _first_audio(sub)
            if track:
                return track
    return None


def pick_sfx(name: str) -> Path | None:
    """sfx/<name>.<ext> (e.g. 'intro'), case-insensitive."""
    if not brand.SFX_DIR.is_dir():
        return None
    for p in sorted(brand.SFX_DIR.iterdir()):
        if p.is_file() and p.stem.lower() == name.lower() and p.suffix.lower() in brand.AUDIO_EXTS:
            return p
    return None


def _duration(video: Path) -> float:
    import make_short  # reuse the ffprobe helper

    return make_short.audio_duration(video)


def add_music_bed(video: Path, out: Path, mood: str | None = None) -> Path:
    """Duck a looped music bed under the voice. Returns `out` on success, else `video`."""
    track = pick_music(mood)
    if not track:
        return video
    dur = _duration(video)
    if dur <= 0:
        return video
    # Same proven graph as the animated music_engine: music ducks whenever the voice is present.
    fc = (
        f"[1:a]volume={brand.MUSIC_VOLUME},aformat=sample_fmts=fltp:channel_layouts=stereo[m];"
        "[0:a]aformat=sample_fmts=fltp:channel_layouts=stereo[voice];"
        "[voice]asplit=2[vmix][vsc];"
        "[m][vsc]sidechaincompress=threshold=0.03:ratio=8:attack=15:release=300[mduck];"
        "[vmix][mduck]amix=inputs=2:duration=first:normalize=0,"
        "loudnorm=I=-15:TP=-1.5:LRA=11[aout]"
    )
    cmd = [
        "ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-i", str(video),
        "-stream_loop", "-1", "-i", str(track), "-filter_complex", fc,
        "-map", "0:v", "-map", "[aout]", "-t", f"{dur:.3f}", "-c:v", "copy",
        "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(out),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    return out if proc.returncode == 0 and out.exists() else video


def add_intro_sting(video: Path, out: Path) -> Path:
    """Mix a one-shot intro sting (sfx/intro.*) at t=0 over the existing audio. No-op if absent."""
    sting = pick_sfx("intro")
    if not sting:
        return video
    dur = _duration(video)
    if dur <= 0:
        return video
    fc = (
        f"[1:a]volume={brand.SFX_VOLUME},aformat=sample_fmts=fltp:channel_layouts=stereo[s];"
        "[0:a]aformat=sample_fmts=fltp:channel_layouts=stereo[a];"
        "[a][s]amix=inputs=2:duration=first:normalize=0[aout]"
    )
    cmd = [
        "ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-i", str(video), "-i", str(sting),
        "-filter_complex", fc, "-map", "0:v", "-map", "[aout]", "-t", f"{dur:.3f}",
        "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(out),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    return out if proc.returncode == 0 and out.exists() else video


def apply(video: Path, outdir: Path, mood: str | None = None, music: bool = True) -> Path:
    """Apply the music bed (optional) + intro sting in place. Safe no-op when no assets exist.

    Replaces `video` on disk so downstream paths (find_video, emit url) keep the same filename.
    """
    cur = video
    tmp_music = outdir / (video.stem + "-music.mp4")
    if music:
        r = add_music_bed(cur, tmp_music, mood)
        if r != cur:
            cur = r
    tmp_sting = outdir / (video.stem + "-sting.mp4")
    r = add_intro_sting(cur, tmp_sting)
    if r != cur:
        cur = r
    if cur == video:
        return video  # nothing applied — leave the file untouched
    os.replace(cur, video)
    for t in (tmp_music, tmp_sting):
        if t != video and t.exists():
            t.unlink(missing_ok=True)
    return video
