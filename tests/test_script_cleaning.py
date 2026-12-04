"""Pasted scripts often contain markdown + stage directions (timecodes, [Hook], **bold**)
that must never be spoken or captioned. `make_short._clean_script_markup` strips them.
"""

import make_short

USER_SCRIPT = """**[0:00–0:08 | Hook]**

Good news for millions of Americans! Inflation is finally showing signs of cooling.

**[0:09–0:30]**

The latest inflation report surprised economists. Prices increased more slowly than expected.

**[1:46–2:00 | Ending]**

The next few months will be crucial.

**Do you think prices will finally start feeling normal again? Follow for more updates!**
"""


def test_stage_directions_and_timecodes_are_removed():
    cleaned = make_short._clean_script_markup(USER_SCRIPT)
    # None of the bracketed direction/timecode text survives.
    assert "[0:00" not in cleaned
    assert "Hook" not in cleaned
    assert "0:09" not in cleaned
    assert "Ending" not in cleaned
    assert "[" not in cleaned and "]" not in cleaned
    # No leftover markdown emphasis markers.
    assert "*" not in cleaned


def test_real_narration_is_kept_verbatim():
    cleaned = make_short._clean_script_markup(USER_SCRIPT)
    assert "Good news for millions of Americans!" in cleaned
    assert "The latest inflation report surprised economists." in cleaned
    assert "The next few months will be crucial." in cleaned
    # The bold call-to-action line is real narration and must be kept (markers stripped).
    assert "Do you think prices will finally start feeling normal again?" in cleaned


def test_plain_script_is_unchanged():
    plain = "First sentence here.\nSecond sentence here."
    assert make_short._clean_script_markup(plain) == plain


# --- stray escape characters in model-written listing text --------------------------------- #
# Real failure: the model returned the description with a doubled-escaped apostrophe
# ("McDonald\\'s"), which is valid JSON, so it parsed to a literal backslash + apostrophe and the
# backslash was uploaded to YouTube verbatim.

def test_strip_stray_escapes_removes_backslash_before_quotes():
    assert make_short._strip_stray_escapes("at McDonald\\'s today") == "at McDonald's today"
    assert make_short._strip_stray_escapes('say \\"hi\\"') == 'say "hi"'


def test_strip_stray_escapes_leaves_clean_text_alone():
    text = "Costco's hot dog, 50% off - C:\\path stays"
    assert make_short._strip_stray_escapes(text) == text


def test_derive_listing_strips_stray_backslashes(monkeypatch):
    reply = {
        "title": "McDonald\\'s Just Launched Budget Meal Deals",
        "description": "New budget-friendly meal deals at McDonald\\'s.",
        "hashtags": ["#McDonalds"],
        "thumb_text": "McDonald\\'s DEALS",
        "broll_queries": ["fast food burger"],
    }
    monkeypatch.setattr(make_short, "_ollama_generate", lambda *a, **k: dict(reply))
    out = make_short.derive_listing("A short script about McDonald's.", "en")
    for key in ("title", "description", "thumb_text"):
        assert "\\" not in out[key], f"{key} still has a stray backslash: {out[key]!r}"
    assert out["description"] == "New budget-friendly meal deals at McDonald's."
    assert out["hashtags"] == ["#McDonalds"]
