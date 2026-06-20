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

from PIL import Image, ImageDraw, ImageFont, features

# raqm (HarfBuzz) lets Pillow shape complex scripts (Devanagari i-matra reordering, Arabic
# joining + bidi) natively. If present we render text as-is; otherwise we fall back to manual
# Arabic reshaping (and Hindi may mis-shape).
_RAQM = features.check("raqm")

VIDEO_W = 1080
VIDEO_H = 1920
MAX_TEXT_W = 960          # wrap width inside the 1080 frame
FONT_SIZE = 56
LINE_SPACING = 16
STROKE = 6
BOTTOM_MARGIN = 230       # distance from frame bottom to caption block
TOP_MARGIN = 260          # distance from frame top to caption block (pos="top")

# Per-language fonts (Pillow renders Devanagari acceptably; Arabic is pre-shaped via reshaper+bidi).
_FONTS = {
    "en": [
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
    ],
    "hi": [
        "/System/Library/Fonts/Supplemental/Devanagari Sangam MN.ttc",
        "/System/Library/Fonts/Supplemental/DevanagariMT.ttc",
    ],
    "ar": [
        "/System/Library/Fonts/Supplemental/Damascus.ttc",
        "/System/Library/Fonts/Supplemental/Baghdad.ttc",
    ],
}


@dataclass
class Overlay:
    name: str       # png filename (relative to outdir)
    y: int          # top-left y for overlay
    start: float
    end: float


def _load_font(size: int, lang: str = "en") -> ImageFont.FreeTypeFont:
    for path in _FONTS.get(lang, _FONTS["en"]) + _FONTS["en"]:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                continue
    return ImageFont.load_default()


_SCRIPT_RANGES = {
    "hi": [(0x0900, 0x097F)],
    "ar": [(0x0600, 0x06FF), (0x0750, 0x077F), (0xFB50, 0xFDFF), (0xFE70, 0xFEFF)],
}


def _clean_for_lang(text: str, lang: str) -> str:
    """Drop characters outside the target script + ASCII (e.g. stray Cyrillic from the LLM),
    which would otherwise render as tofu boxes."""
    ranges = _SCRIPT_RANGES.get(lang)
    if not ranges:
        return text
    keep = []
    for ch in text:
        o = ord(ch)
        if ch.isascii() or ch.isspace() or any(a <= o <= b for a, b in ranges):
            keep.append(ch)
    return "".join(keep).strip()


def _shape(text: str, lang: str) -> str:
    """Return display-ready text. With raqm, Pillow shapes everything itself. Without it,
    Arabic still needs manual reshaping (letter joining) + RTL reordering."""
    if _RAQM:
        return text
    if lang == "ar":
        try:
            import arabic_reshaper
            from bidi.algorithm import get_display

            return get_display(arabic_reshaper.reshape(text))
        except Exception:  # noqa: BLE001
            return text
    return text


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


def _render_png(text: str, path: Path, lang: str = "en") -> int:
    """Render `text` (word-wrapped, centered, white w/ black stroke) to a transparent PNG.
    Returns the image height."""
    font = _load_font(FONT_SIZE, lang)
    text = _clean_for_lang(text, lang)
    measure = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    lines = _wrap(measure, text, font, MAX_TEXT_W)

    ascent, descent = font.getmetrics()
    line_h = ascent + descent + LINE_SPACING
    height = line_h * len(lines) + 2 * STROKE
    img = Image.new("RGBA", (VIDEO_W, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    y = STROKE
    for line in lines:
        shaped = _shape(line, lang)
        w = draw.textlength(shaped, font=font)
        x = (VIDEO_W - w) / 2
        draw.text(
            (x, y),
            shaped,
            font=font,
            fill=(255, 255, 255, 255),
            stroke_width=STROKE,
            stroke_fill=(0, 0, 0, 235),
        )
        y += line_h
    img.save(path)
    return height


HEADLINE_TOP = 120                      # px from the top of the 1080x1920 frame
HEADLINE_MAX_LINES = 2
HEADLINE_MAX_W = VIDEO_W - 90
HEADLINE_SIZES = (78, 70, 62, 54, 46, 40)
HEADLINE_WHITE = (255, 255, 255, 255)
HEADLINE_COLORS = [(255, 214, 10, 255), (34, 211, 238, 255)]  # yellow, cyan accents
HEADLINE_STOPWORDS = {
    "the", "a", "an", "of", "to", "in", "on", "for", "and", "or", "with", "most",
    "top", "best", "my", "your", "this", "that", "is", "are", "it", "vs", "at",
    "by", "from", "how", "why", "what", "you", "we", "they", "his", "her",
}


def _pick_highlight_indices(words: list[str]) -> set[int]:
    """Pick up to two content words (longest, non-stopword) to colour-highlight."""
    cands = [
        (i, w) for i, w in enumerate(words)
        if w.strip("!?.,:;").lower() not in HEADLINE_STOPWORDS and len(w.strip("!?.,:;")) >= 3
    ]
    cands.sort(key=lambda t: len(t[1]), reverse=True)
    return {i for i, _ in cands[:2]}


def _layout_headline(words: list[str]):
    """Choose the largest font that wraps the words into at most HEADLINE_MAX_LINES lines.
    Returns (font, space_width, lines) where each line is a list of (index, word, word_width)."""
    measure = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    font = _load_font(HEADLINE_SIZES[-1])
    lines: list[list[tuple[int, str, float]]] = []
    space = 0.0
    for size in HEADLINE_SIZES:
        font = _load_font(size)
        space = measure.textlength(" ", font=font)
        lines = []
        cur: list[tuple[int, str, float]] = []
        cur_w = 0.0
        for i, w in enumerate(words):
            ww = measure.textlength(w, font=font)
            new_w = ww if not cur else cur_w + space + ww
            if cur and new_w > HEADLINE_MAX_W:
                lines.append(cur)
                cur, cur_w = [(i, w, ww)], ww
            else:
                cur.append((i, w, ww))
                cur_w = new_w
        if cur:
            lines.append(cur)
        if len(lines) <= HEADLINE_MAX_LINES:
            return font, space, lines
    return font, space, lines[:HEADLINE_MAX_LINES]  # didn't fit even at smallest


def _render_headline_simple(text: str, path: Path, lang: str) -> int:
    """Single-colour hook title (max 2 lines, auto-shrink) for non-Latin scripts (hi/ar)."""
    measure = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    font = _load_font(HEADLINE_SIZES[-1], lang)
    text = _clean_for_lang(text, lang)
    lines = [text]
    for size in HEADLINE_SIZES:
        font = _load_font(size, lang)
        wrapped = _wrap(measure, text, font, HEADLINE_MAX_W)
        lines = wrapped[:HEADLINE_MAX_LINES]
        if len(wrapped) <= HEADLINE_MAX_LINES:
            break
    stroke = max(4, round(font.size / 9))
    ascent, descent = font.getmetrics()
    line_h = ascent + descent + 12
    height = line_h * len(lines) + 2 * stroke
    img = Image.new("RGBA", (VIDEO_W, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    y = stroke
    for line in lines:
        shaped = _shape(line, lang)
        w = draw.textlength(shaped, font=font)
        draw.text(((VIDEO_W - w) / 2, y), shaped, font=font, fill=HEADLINE_WHITE,
                  stroke_width=stroke, stroke_fill=(0, 0, 0, 240))
        y += line_h
    img.save(path)
    return height


def _render_headline_png(text: str, path: Path, lang: str = "en") -> int:
    """Render a bold uppercase hook title (max 2 lines) with two colour-highlighted words."""
    if lang != "en":
        return _render_headline_simple(text, path, lang)
    words = text.upper().split()
    highlight = _pick_highlight_indices(words)
    colors = {idx: HEADLINE_COLORS[k % len(HEADLINE_COLORS)] for k, idx in enumerate(sorted(highlight))}

    font, space, lines = _layout_headline(words)
    stroke = max(4, round(font.size / 9))
    ascent, descent = font.getmetrics()
    line_h = ascent + descent + 12
    height = line_h * len(lines) + 2 * stroke
    img = Image.new("RGBA", (VIDEO_W, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    y = stroke
    for line in lines:
        total = sum(ww for _, _, ww in line) + space * max(0, len(line) - 1)
        x = (VIDEO_W - total) / 2
        for i, w, ww in line:
            draw.text(
                (x, y),
                w,
                font=font,
                fill=colors.get(i, HEADLINE_WHITE),
                stroke_width=stroke,
                stroke_fill=(0, 0, 0, 240),
            )
            x += ww + space
        y += line_h
    img.save(path)
    return height


def build_headline_overlay(
    title: str, outdir: Path, prefix: str, duration: float, lang: str = "en"
) -> Overlay | None:
    """A full-duration hook headline pinned near the top of the clip."""
    title = (title or "").strip()
    if not title:
        return None
    png = outdir / f"{prefix}-headline.png"
    _render_headline_png(title, png, lang)
    return Overlay(name=png.name, y=HEADLINE_TOP, start=0.0, end=duration)


def build_caption_overlays(
    lines: list[tuple[str, float, float]], outdir: Path, prefix: str, lang: str = "en",
    pos: str = "bottom",
) -> list[Overlay]:
    overlays: list[Overlay] = []
    for k, (text, start, end) in enumerate(lines):
        text = text.strip()
        if not text or end <= start:
            continue
        png = outdir / f"{prefix}-cap-{k}.png"
        height = _render_png(text, png, lang)
        y = TOP_MARGIN if pos == "top" else VIDEO_H - height - BOTTOM_MARGIN
        overlays.append(Overlay(name=png.name, y=max(0, y), start=start, end=end))
    return overlays
