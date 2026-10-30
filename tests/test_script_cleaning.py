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
