"""Caption rendering without libass.

This ffmpeg build lacks the `subtitles`/`drawtext` filters (no libass/freetype), so we render
each caption line to a transparent PNG with Pillow and composite it onto the clip using ffmpeg's
core `overlay` filter, gated to the line's time window with `enable='between(t,cs,ce)'`.

Public API:
    build_caption_overlays(lines, outdir, prefix) -> list[Overlay]
        lines: list of (text, start_sec, end_sec) relative to the CLIP start.
    Overlay: dataclass with png path (name), y position, start, end.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

VIDEO_W = 1080
VIDEO_H = 1920
MAX_TEXT_W = 960          # wrap width inside the 1080 frame
FONT_SIZE = 56
LINE_SPACING = 16
STROKE = 6
BOTTOM_MARGIN = 230       # distance from frame bottom to caption block

_FONT_CANDIDATES = [
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
]


@dataclass
class Overlay:
    name: str       # png filename (relative to outdir)
    y: int          # top-left y for overlay
    start: float
    end: float


def _load_font(size: int) -> ImageFont.FreeTypeFont:
    for path in _FONT_CANDIDATES:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                continue
    return ImageFont.load_default()


def _wrap(draw: ImageDraw.ImageDraw, text: str, font, max_w: int) -> list[str]:
    words = text.split()
    lines: list[str] = []
    cur = ""
    for w in words:
        trial = f"{cur} {w}".strip()
        if draw.textlength(trial, font=font) <= max_w or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def _render_png(text: str, path: Path) -> int:
    """Render `text` (word-wrapped, centered, white w/ black stroke) to a transparent PNG.
    Returns the image height."""
    font = _load_font(FONT_SIZE)
    measure = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    lines = _wrap(measure, text, font, MAX_TEXT_W)

    ascent, descent = font.getmetrics()
    line_h = ascent + descent + LINE_SPACING
    height = line_h * len(lines) + 2 * STROKE
    img = Image.new("RGBA", (VIDEO_W, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    y = STROKE
    for line in lines:
        w = draw.textlength(line, font=font)
        x = (VIDEO_W - w) / 2
        draw.text(
            (x, y),
            line,
            font=font,
            fill=(255, 255, 255, 255),
            stroke_width=STROKE,
            stroke_fill=(0, 0, 0, 235),
        )
        y += line_h
    img.save(path)
    return height


HEADLINE_FONT_SIZE = 74
HEADLINE_TOP = 120          # px from the top of the 1080x1920 frame
HEADLINE_STROKE = 8


def _render_headline_png(text: str, path: Path) -> int:
    """Render a big, bold, uppercase hook title (centered, white w/ heavy black stroke)."""
    font = _load_font(HEADLINE_FONT_SIZE)
    measure = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    lines = _wrap(measure, text.upper(), font, VIDEO_W - 90)[:3]  # at most 3 lines

    ascent, descent = font.getmetrics()
    line_h = ascent + descent + 12
    height = line_h * len(lines) + 2 * HEADLINE_STROKE
    img = Image.new("RGBA", (VIDEO_W, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    y = HEADLINE_STROKE
    for line in lines:
        w = draw.textlength(line, font=font)
        x = (VIDEO_W - w) / 2
        draw.text(
            (x, y),
            line,
            font=font,
            fill=(255, 255, 255, 255),
            stroke_width=HEADLINE_STROKE,
            stroke_fill=(0, 0, 0, 240),
        )
        y += line_h
    img.save(path)
    return height


def build_headline_overlay(title: str, outdir: Path, prefix: str, duration: float) -> Overlay | None:
    """A full-duration hook headline pinned near the top of the clip."""
    title = (title or "").strip()
    if not title:
        return None
    png = outdir / f"{prefix}-headline.png"
    _render_headline_png(title, png)
    return Overlay(name=png.name, y=HEADLINE_TOP, start=0.0, end=duration)


def build_caption_overlays(
    lines: list[tuple[str, float, float]], outdir: Path, prefix: str
) -> list[Overlay]:
    overlays: list[Overlay] = []
    for k, (text, start, end) in enumerate(lines):
        text = text.strip()
        if not text or end <= start:
            continue
        png = outdir / f"{prefix}-cap-{k}.png"
        height = _render_png(text, png)
        y = VIDEO_H - height - BOTTOM_MARGIN
        overlays.append(Overlay(name=png.name, y=max(0, y), start=start, end=end))
    return overlays
