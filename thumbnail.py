"""Generate a click-worthy thumbnail for a Short and bake it into the video's first frame.

Unverified YouTube channels can't upload a custom thumbnail via the API, so instead we render a
branded cover and **prepend it as the opening frame of the video** — YouTube then uses that frame
as the thumbnail, no verification needed. The cover is vertical (1080x1920) so it matches the Short.

Style mirrors successful U.S. creators: a large subject image, punched-up contrast/colour, and a
bold 2-5 word ALL-CAPS hook with a heavy outline and one or two accent-coloured keywords.

The subject image comes from whatever the pipeline already produced:
  - clip mode:      an ffmpeg frame grab from the source video (a real face/subject),
  - animated mode:  a generated scene PNG,
  - create/script:  a frame from the finished short.

Reuses the font/shaping/highlight helpers from captions_overlay so fonts and non-Latin handling
(Hindi/Arabic) stay consistent with the burned-in captions. ffmpeg is invoked with explicit,
logged arg lists. Every step is best-effort: failure returns None / the untouched video.
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageOps

import brand
from captions_overlay import (
    _clean_for_lang,
    _load_font,
    _pick_highlight_indices,
    _shape,
)

HEADLINE_COLORS = brand.ACCENT_COLORS  # shared brand palette (yellow, cyan)
_WHITE = (255, 255, 255)
_VIDEO_SUFFIXES = {".mp4", ".mov", ".mkv", ".webm", ".m4v"}
# Font sizes as a fraction of frame width, largest first — so text scales to any canvas size.
_FONT_FRACTIONS = (0.155, 0.136, 0.118, 0.102, 0.088, 0.076, 0.066, 0.058, 0.050)
_MAX_LINES = 3


@dataclass(frozen=True)
class _Layout:
    w: int
    h: int
    margin_x: int
    bottom_margin: int
    max_text_w: int
    font_sizes: tuple[int, ...]


def _layout(size: tuple[int, int]) -> _Layout:
    w, h = size
    margin_x = round(w * 0.075)
    return _Layout(
        w=w,
        h=h,
        margin_x=margin_x,
        bottom_margin=round(h * (0.10 if h > w else 0.09)),  # sit in the lower third when tall
        max_text_w=w - 2 * margin_x,
        font_sizes=tuple(max(24, round(w * f)) for f in _FONT_FRACTIONS),
    )


def grab_frame(video: Path, t: float, dest: Path) -> bool:
    """Extract a single frame from `video` at time `t` (seconds) as a JPG. Returns success."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg", "-nostdin", "-loglevel", "error", "-y",
        "-ss", f"{max(0.0, t):.2f}", "-i", str(video),
        "-frames:v", "1", "-q:v", "2", str(dest),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    return proc.returncode == 0 and dest.exists()


def _base_image(src: Path | None, lay: _Layout) -> Image.Image:
    """Load `src` cover-cropped to the layout size and punched up; a gradient if it can't be read."""
    try:
        if src is None:
            raise FileNotFoundError
        im = Image.open(src).convert("RGB")
        # Cover-crop to exact size, biased slightly upward where faces usually sit.
        im = ImageOps.fit(im, (lay.w, lay.h), method=Image.LANCZOS, centering=(0.5, 0.4))
        im = ImageEnhance.Color(im).enhance(1.35)      # bright, saturated
        im = ImageEnhance.Contrast(im).enhance(1.12)   # high contrast
        im = ImageEnhance.Brightness(im).enhance(1.05)
        return im
    except Exception:  # noqa: BLE001 — any decode/format issue falls back to a gradient
        return _gradient(lay)


def _gradient(lay: _Layout) -> Image.Image:
    """A deep blue→violet gradient, used when no usable base image exists."""
    top, bottom = (24, 28, 64), (76, 20, 92)
    grad = Image.new("RGB", (lay.w, lay.h))
    px = grad.load()
    for y in range(lay.h):
        f = y / (lay.h - 1)
        row = tuple(round(top[c] + (bottom[c] - top[c]) * f) for c in range(3))
        for x in range(lay.w):
            px[x, y] = row
    return grad


def _apply_bottom_scrim(im: Image.Image, lay: _Layout) -> Image.Image:
    """Darken the lower part of the frame so bold text stays legible over any image."""
    mask = Image.new("L", (lay.w, lay.h), 0)
    draw = ImageDraw.Draw(mask)
    band_top = int(lay.h * 0.45)
    for y in range(band_top, lay.h):
        alpha = int(220 * (y - band_top) / (lay.h - band_top))
        draw.line([(0, y), (lay.w, y)], fill=alpha)
    black = Image.new("RGB", (lay.w, lay.h), (0, 0, 0))
    return Image.composite(black, im, mask)


def _fit_lines(words: list[str], lang: str, lay: _Layout):
    """Largest font that wraps `words` into <= _MAX_LINES lines within the text width.

    Returns (font, space_width, lines) where each line is a list of (index, word, width)."""
    measure = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    font = _load_font(lay.font_sizes[-1], lang)
    space = measure.textlength(" ", font=font)
    lines: list[list[tuple[int, str, float]]] = []
    for size in lay.font_sizes:
        font = _load_font(size, lang)
        space = measure.textlength(" ", font=font)
        lines = []
        cur: list[tuple[int, str, float]] = []
        cur_w = 0.0
        for i, w in enumerate(words):
            ww = measure.textlength(w, font=font)
            new_w = ww if not cur else cur_w + space + ww
            if cur and new_w > lay.max_text_w:
                lines.append(cur)
                cur, cur_w = [(i, w, ww)], ww
            else:
                cur.append((i, w, ww))
                cur_w = new_w
        if cur:
            lines.append(cur)
        fits = len(lines) <= _MAX_LINES and all(
            sum(x[2] for x in ln) + space * max(0, len(ln) - 1) <= lay.max_text_w for ln in lines
        )
        if fits:
            return font, space, lines
    return font, space, lines[:_MAX_LINES]


def _draw_text_en(im: Image.Image, text: str, lay: _Layout) -> None:
    """Bold ALL-CAPS hook, bottom-anchored, heavy black outline, up to two accent-coloured words."""
    words = text.upper().split()
    if not words:
        return
    highlight = _pick_highlight_indices(words)
    colors = {idx: HEADLINE_COLORS[k % len(HEADLINE_COLORS)][:3]
              for k, idx in enumerate(sorted(highlight))}
    font, space, lines = _fit_lines(words, "en", lay)
    stroke = max(6, round(font.size / 9))
    ascent, descent = font.getmetrics()
    line_h = ascent + descent + round(font.size * 0.14)
    total_h = line_h * len(lines)
    draw = ImageDraw.Draw(im)
    y = lay.h - lay.bottom_margin - total_h
    for line in lines:
        total_w = sum(ww for _, _, ww in line) + space * max(0, len(line) - 1)
        x = (lay.w - total_w) / 2
        for i, w, ww in line:
            draw.text((x, y), w, font=font, fill=colors.get(i, _WHITE),
                      stroke_width=stroke, stroke_fill=(0, 0, 0))
            x += ww + space
        y += line_h


def _draw_text_shaped(im: Image.Image, text: str, lang: str, lay: _Layout) -> None:
    """Non-Latin (hi/ar): shape + bidi the text, single white colour, bottom-anchored."""
    text = _clean_for_lang(text, lang)
    measure = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    font = _load_font(lay.font_sizes[-1], lang)
    for size in lay.font_sizes:
        font = _load_font(size, lang)
        if measure.textlength(_shape(text, lang), font=font) <= lay.max_text_w:
            break
    stroke = max(6, round(font.size / 9))
    ascent, descent = font.getmetrics()
    line_h = ascent + descent + round(font.size * 0.14)
    draw = ImageDraw.Draw(im)
    shaped = _shape(text, lang)
    w = measure.textlength(shaped, font=font)
    y = lay.h - lay.bottom_margin - line_h
    draw.text(((lay.w - w) / 2, y), shaped, font=font, fill=_WHITE,
              stroke_width=stroke, stroke_fill=(0, 0, 0))


def render(
    base_image: Path | None,
    text: str,
    dest: Path,
    lang: str = "en",
    size: tuple[int, int] = (brand.VIDEO_W, brand.VIDEO_H),
) -> Path | None:
    """Compose a branded cover from `base_image` + the hook `text`. Returns dest or None."""
    lay = _layout(size)
    try:
        im = _apply_bottom_scrim(_base_image(base_image, lay), lay)
        if (text or "").strip():
            if lang == "en":
                _draw_text_en(im, text, lay)
            else:
                _draw_text_shaped(im, text, lang, lay)
        dest.parent.mkdir(parents=True, exist_ok=True)
        im.save(dest, "JPEG", quality=90)
        return dest
    except Exception:  # noqa: BLE001 — a thumbnail is optional; never break the render
        return None


def build(
    base: Path | None,
    text: str,
    dest: Path,
    lang: str = "en",
    at: float | None = None,
    size: tuple[int, int] = (brand.VIDEO_W, brand.VIDEO_H),
) -> Path | None:
    """Build a cover image. If `base` is a video, grab a frame at `at` seconds first."""
    src = base
    if base is not None and base.suffix.lower() in _VIDEO_SUFFIXES:
        frame = dest.with_name(dest.stem + "-frame.jpg")
        src = frame if grab_frame(base, at or 0.0, frame) else None
    return render(src, text, dest, lang, size)


def prepend_poster(
    video: Path,
    poster: Path,
    outdir: Path,
    hold: float = brand.POSTER_HOLD,
    fps: int = 30,
) -> Path:
    """Prepend `poster` (held `hold` seconds) as the video's opening frame, in place.

    The poster becomes YouTube's auto thumbnail — no verified channel needed. Best-effort: on any
    ffmpeg failure the original video is left untouched. Returns `video`.
    """
    if not poster.exists():
        return video
    poster_clip = outdir / (video.stem + "-poster.mp4")
    combined = outdir / (video.stem + "-withposter.mp4")
    # 1) A short silent clip of the poster at the video's geometry.
    make_clip = subprocess.run(
        [
            "ffmpeg", "-nostdin", "-loglevel", "error", "-y",
            "-loop", "1", "-t", f"{hold:.2f}", "-i", str(poster),
            "-f", "lavfi", "-t", f"{hold:.2f}", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100",
            "-vf", f"scale={brand.VIDEO_W}:{brand.VIDEO_H},setsar=1,fps={fps},format=yuv420p",
            "-c:v", "libx264", "-preset", "veryfast", "-c:a", "aac", "-b:a", "160k",
            "-shortest", str(poster_clip),
        ],
        capture_output=True, text=True,
    )
    if make_clip.returncode != 0 or not poster_clip.exists():
        return video
    # 2) Concat poster + video (the concat filter re-encodes, so minor param diffs are fine).
    concat = subprocess.run(
        [
            "ffmpeg", "-nostdin", "-loglevel", "error", "-y",
            "-i", str(poster_clip), "-i", str(video),
            "-filter_complex", "[0:v][0:a][1:v][1:a]concat=n=2:v=1:a=1[v][a]",
            "-map", "[v]", "-map", "[a]",
            "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(combined),
        ],
        capture_output=True, text=True,
    )
    poster_clip.unlink(missing_ok=True)
    if concat.returncode != 0 or not combined.exists():
        combined.unlink(missing_ok=True)
        return video
    import os

    os.replace(combined, video)
    return video
