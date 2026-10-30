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

import re
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, features

import brand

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

# Fonts come from the shared brand kit so captions and thumbnails always match (Pillow renders
# Devanagari acceptably; Arabic is pre-shaped via reshaper+bidi).
_FONTS = brand.FONTS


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


# --- Money-word emphasis (English captions) ---------------------------------------------------
# Colour the money/number words so the "wallet" value pops on screen at the 9-15s drop-off point.
# Direction-aware: red when the line implies costs going UP, green when DOWN, else brand yellow.
_MONEY_WORD = re.compile(
    r"[$£€]|\d|%|\b(billion|trillion|million|thousand|thousands|percent|dollars?|cents?)\b", re.I
)
_UP_WORDS = re.compile(
    r"\b(rise|rising|rose|soar\w*|surg\w*|jump\w*|hik\w*|spike[ds]?|spiking|climb\w*|higher|"
    r"expensive|pricier|skyrocket\w*|increas\w*|costlier|surge)\b",
    re.I,
)
_DOWN_WORDS = re.compile(
    r"\b(drop\w*|fall\w*|fell|plung\w*|cut|cuts|cheaper|lower|slump\w*|save|saves|saving|savings|"
    r"discount\w*|declin\w*|crash\w*)\b",
    re.I,
)
_MONEY_RED = (255, 69, 58, 255)      # costs going up
_MONEY_GREEN = (48, 209, 88, 255)    # savings / going down
_MONEY_YELLOW = (255, 214, 10, 255)  # neutral emphasis (brand yellow)


def _money_color(text: str) -> tuple[int, int, int, int]:
    up, down = bool(_UP_WORDS.search(text)), bool(_DOWN_WORDS.search(text))
    if up and not down:
        return _MONEY_RED
    if down and not up:
        return _MONEY_GREEN
    return _MONEY_YELLOW


def _is_money_word(word: str) -> bool:
    return bool(_MONEY_WORD.search(word))


def _render_caption_colored(text: str, path: Path, frame_w: int, font_size: int) -> int:
    """English caption render with money/number words drawn in an emphasis colour (word-level),
    the rest white — all with the same black stroke. Word-wrapped + centered like the plain path."""
    font = _load_font(font_size, "en")
    measure = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    max_text_w = round(frame_w * MAX_TEXT_W / VIDEO_W)
    highlight = _money_color(text)
    space_w = measure.textlength(" ", font=font)

    wlines: list[list[str]] = []
    for para in text.split("\n"):
        cur: list[str] = []
        cur_w = 0.0
        for word in para.split():
            ww = measure.textlength(word, font=font)
            trial = ww if not cur else cur_w + space_w + ww
            if cur and trial > max_text_w:
                wlines.append(cur)
                cur, cur_w = [word], ww
            else:
                cur.append(word)
                cur_w = trial
        if cur:
            wlines.append(cur)
    if not wlines:
        wlines = [[""]]

    ascent, descent = font.getmetrics()
    line_h = ascent + descent + LINE_SPACING
    height = line_h * len(wlines) + 2 * STROKE
    img = Image.new("RGBA", (frame_w, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    y = STROKE
    for line in wlines:
        widths = [measure.textlength(w, font=font) for w in line]
        total = sum(widths) + space_w * max(0, len(line) - 1)
        x = (frame_w - total) / 2
        for word, ww in zip(line, widths):
            fill = highlight if _is_money_word(word) else (255, 255, 255, 255)
            draw.text((x, y), word, font=font, fill=fill, stroke_width=STROKE, stroke_fill=(0, 0, 0, 235))
            x += ww + space_w
        y += line_h
    img.save(path)
    return height


def _render_png(
    text: str,
    path: Path,
    lang: str = "en",
    frame_w: int = VIDEO_W,
    font_size: int = FONT_SIZE,
) -> int:
    """Render `text` (word-wrapped, centered, white w/ black stroke) to a transparent PNG.
    Returns the image height.

    `frame_w` is the width of the PNG (must match the video's width so the overlay can be
    composited at x=0); the wrap width scales with it so 16:9 frames don't wrap too early.
    """
    text = _clean_for_lang(text, lang)
    if lang == "en":
        # English captions get money-word colour emphasis (word-level); other scripts keep the
        # uniform white path so complex shaping (Devanagari/Arabic) is never broken.
        return _render_caption_colored(text, path, frame_w, font_size)
    font = _load_font(font_size, lang)
    measure = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    max_text_w = round(frame_w * MAX_TEXT_W / VIDEO_W)
    # Explicit newlines are hard breaks — a lyric couplet must keep its two lines apart
    # instead of reflowing into one paragraph. Each is then word-wrapped to fit the frame.
    lines: list[str] = []
    for para in text.split("\n"):
        para = para.strip()
        if para:
            lines.extend(_wrap(measure, para, font, max_text_w))

    ascent, descent = font.getmetrics()
    line_h = ascent + descent + LINE_SPACING
    height = line_h * len(lines) + 2 * STROKE
    img = Image.new("RGBA", (frame_w, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    y = STROKE
    for line in lines:
        shaped = _shape(line, lang)
        w = draw.textlength(shaped, font=font)
        x = (frame_w - w) / 2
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
HEADLINE_WHITE = brand.TEXT_WHITE
HEADLINE_COLORS = brand.ACCENT_COLORS  # yellow, cyan accents (shared brand palette)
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


def _render_series_badge_png(text: str, path: Path, lang: str = "en") -> int:
    """Render the small persistent channel mark: accent text on a translucent dark pill."""
    font = _load_font(brand.SERIES_BADGE_SIZE, lang)
    measure = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    shaped = _shape(_clean_for_lang(text, lang), lang)
    text_w = measure.textlength(shaped, font=font)
    ascent, descent = font.getmetrics()
    pad_x, pad_y = 26, 12
    chip_w = int(text_w) + 2 * pad_x
    chip_h = ascent + descent + 2 * pad_y
    img = Image.new("RGBA", (VIDEO_W, chip_h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    x0 = (VIDEO_W - chip_w) // 2
    draw.rounded_rectangle(
        [x0, 0, x0 + chip_w, chip_h], radius=chip_h // 2, fill=(0, 0, 0, 140)
    )
    draw.text(((VIDEO_W - text_w) / 2, pad_y), shaped, font=font, fill=brand.ACCENT_COLORS[0])
    img.save(path)
    return chip_h


def build_series_badge(
    outdir: Path, prefix: str, duration: float, lang: str = "en"
) -> Overlay | None:
    """The always-on channel mark, for format recognition across videos.

    Runs the WHOLE clip: its job is that a viewer who saw yesterday's Short recognises this one
    instantly. Small and low-contrast on purpose — it must never compete with the hook, which owns
    the first seconds. Returns None when disabled or the clip has no duration.
    """
    text = (brand.SERIES_BADGE_TEXT or "").strip()
    if not text or duration <= 0:
        return None
    png = outdir / f"{prefix}-series.png"
    _render_series_badge_png(text, png, lang)
    return Overlay(name=png.name, y=max(0, brand.SERIES_BADGE_Y), start=0.0, end=duration)


def _render_subscribe_png(text: str, path: Path, lang: str = "en") -> int:
    """Render a compact red SUBSCRIBE chip, centred, on a transparent full-width strip."""
    font = _load_font(52, lang)
    measure = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    shaped = _shape(_clean_for_lang(text, lang), lang)
    text_w = measure.textlength(shaped, font=font)
    ascent, descent = font.getmetrics()
    pad_x, pad_y = 44, 20
    chip_w = int(text_w) + 2 * pad_x
    chip_h = ascent + descent + 2 * pad_y
    img = Image.new("RGBA", (VIDEO_W, chip_h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    x0 = (VIDEO_W - chip_w) // 2
    draw.rounded_rectangle(
        [x0, 0, x0 + chip_w, chip_h], radius=chip_h // 2, fill=brand.SUBSCRIBE_RED
    )
    draw.text(
        ((VIDEO_W - text_w) / 2, pad_y), shaped, font=font, fill=brand.TEXT_WHITE
    )
    img.save(path)
    return chip_h


def build_subscribe_cue(
    outdir: Path, prefix: str, duration: float, lang: str = "en"
) -> Overlay | None:
    """A SUBSCRIBE chip shown EARLY, while viewers are still watching.

    Average Short view duration is only a few seconds, so an ask placed at the end converts nobody.
    Unlike a spoken outro this costs no runtime, so it does not
    hurt the completion percentage a Short is ranked on. Returns None when disabled or when the
    clip is too short for the configured window.
    """
    text = (brand.SUBSCRIBE_CUE_TEXT or "").strip()
    if not text:
        return None
    start = max(0.0, brand.SUBSCRIBE_CUE_START)
    end = min(brand.SUBSCRIBE_CUE_END, duration)
    if end <= start:
        return None
    png = outdir / f"{prefix}-subscribe.png"
    _render_subscribe_png(text, png, lang)
    return Overlay(name=png.name, y=max(0, brand.SUBSCRIBE_CUE_Y), start=start, end=end)


def build_caption_overlays(
    lines: list[tuple[str, float, float]], outdir: Path, prefix: str, lang: str = "en",
    pos: str = "bottom",
    frame: tuple[int, int] = (VIDEO_W, VIDEO_H),
    font_size: int = FONT_SIZE,
    bottom_margin: int = BOTTOM_MARGIN,
) -> list[Overlay]:
    """Render one transparent PNG per timed line, positioned for a `frame`-sized video.

    Defaults reproduce the 1080x1920 Shorts layout; the full-video pipeline passes a
    1920x1080 frame with its own margin so lyrics sit correctly in a landscape cut.
    """
    frame_w, frame_h = frame
    overlays: list[Overlay] = []
    for k, (text, start, end) in enumerate(lines):
        text = text.strip()
        if not text or end <= start:
            continue
        png = outdir / f"{prefix}-cap-{k}.png"
        height = _render_png(text, png, lang, frame_w, font_size)
        y = TOP_MARGIN if pos == "top" else frame_h - height - bottom_margin
        overlays.append(Overlay(name=png.name, y=max(0, y), start=start, end=end))
    return overlays
