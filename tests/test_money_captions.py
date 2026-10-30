"""English captions colour money/number words (the on-screen "wallet" value) so the emphasis
survives the 9-15s retention drop-off. Direction-aware: red when costs rise, green when they
fall, brand yellow otherwise. Non-Latin scripts keep the uniform-white path untouched.
"""

from PIL import Image

import captions_overlay as co


def test_money_color_direction():
    assert co._money_color("Gas prices soar to a record high") == co._MONEY_RED
    assert co._money_color("Prices drop and you save at the pump") == co._MONEY_GREEN
    assert co._money_color("Amazon is worth 2 trillion dollars") == co._MONEY_YELLOW
    # Mixed signals fall back to the neutral emphasis colour.
    assert co._money_color("prices rise then fall") == co._MONEY_YELLOW


def test_is_money_word():
    for w in ("$450", "37%", "billion", "trillion", "6.58", "$5.94", "dollars"):
        assert co._is_money_word(w), w
    for w in ("apple", "rises", "the", "wallet"):
        assert not co._is_money_word(w), w


def _colors(path):
    img = Image.open(path).convert("RGBA")
    return {px for px in img.getdata() if px[3] > 0}


def test_english_caption_has_colored_money_pixels(tmp_path):
    p = tmp_path / "cap.png"
    co._render_png("Gas jumped to $5 a gallon", p, lang="en")
    colors = _colors(p)
    # The red emphasis colour (opaque) must appear somewhere in the rendered caption.
    assert any(abs(r - 255) < 30 and g < 120 and b < 120 for (r, g, b, a) in colors if a == 255)
    # Plain white text is still present for the non-money words.
    assert any(r > 240 and g > 240 and b > 240 for (r, g, b, a) in colors if a == 255)


def test_non_english_caption_stays_uniform_white(tmp_path):
    p = tmp_path / "hi.png"
    co._render_png("दाम बढ़ गया", p, lang="hi")
    # Every opaque fill pixel is grey/white (r≈g≈b) — the anti-aliased white path — with no
    # coloured channel skew, so none of the red/green/yellow emphasis colours leaked in.
    for r, g, b, a in _colors(p):
        if a == 255:
            assert max(r, g, b) - min(r, g, b) <= 6, (r, g, b)
