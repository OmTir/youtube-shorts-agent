"""Caption PNG rendering — frame sizing and hard line breaks.

The full-video pipeline renders 1920x1080 lyric cards through the same renderer the 1080x1920
Shorts use, so both the frame size and the treatment of embedded newlines have to be right.
"""

from PIL import Image

import captions_overlay as cap


def test_render_png_defaults_to_the_shorts_frame_width(tmp_path):
    png = tmp_path / "cap.png"
    cap._render_png("hello world", png)
    assert Image.open(png).width == cap.VIDEO_W  # 1080 — unchanged for existing callers


def test_render_png_honours_an_explicit_frame_width(tmp_path):
    png = tmp_path / "cap.png"
    cap._render_png("hello world", png, "en", frame_w=1920)
    assert Image.open(png).width == 1920


def test_embedded_newline_is_a_hard_break(tmp_path):
    """A lyric couplet must render as two rows, not reflow into one paragraph.

    Both strings hold the same words at the same width; only the newline differs, so the
    two-row version must be measurably taller.
    """
    one_line = tmp_path / "one.png"
    two_line = tmp_path / "two.png"
    h1 = cap._render_png("Jai Hanuman", one_line, "en", frame_w=1920)
    h2 = cap._render_png("Jai\nHanuman", two_line, "en", frame_w=1920)
    assert h2 > h1
    assert Image.open(two_line).height == h2


def test_build_caption_overlays_positions_for_a_landscape_frame(tmp_path):
    lines = [("first card", 0.0, 5.0), ("second card", 5.0, 10.0)]
    overlays = cap.build_caption_overlays(
        lines,
        tmp_path,
        "full",
        "en",
        pos="bottom",
        frame=(1920, 1080),
        font_size=64,
        bottom_margin=130,
    )
    assert len(overlays) == 2
    for ov in overlays:
        img = Image.open(tmp_path / ov.name)
        assert img.width == 1920
        # Sits inside the 1080-tall frame, above the bottom margin.
        assert 0 < ov.y < 1080
        assert ov.y + img.height <= 1080


def test_build_caption_overlays_skips_empty_and_zero_length_lines(tmp_path):
    lines = [("", 0.0, 5.0), ("   ", 5.0, 6.0), ("real", 6.0, 6.0), ("kept", 6.0, 9.0)]
    overlays = cap.build_caption_overlays(lines, tmp_path, "full", "en")
    assert len(overlays) == 1
