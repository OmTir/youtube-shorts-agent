"""The body-word cap keeps Shorts ~25-30s by trimming the small model's overshoot while always
preserving the opening and the comment-question ending.
"""

import make_short

_TEN = "one two three four five six seven eight nine ten"  # a 10-word sentence


def test_cap_trims_middle_keeps_first_and_ending():
    lines = [f"S{i} {_TEN}" for i in range(5)] + ["Would you buy this? Comment below."]
    out = make_short._cap_body_words(lines, budget=25)
    assert out[0] == lines[0]  # opening kept
    assert out[-1] == lines[-1]  # ending (comment question) always kept
    assert len(out) < len(lines)  # middle trimmed
    # Body (everything but the ending) stays within budget.
    body_words = sum(len(s.split()) for s in out[:-1])
    assert body_words <= 25


def test_cap_is_noop_when_within_budget():
    lines = ["A short line.", "Another short line.", "Would you? Comment below."]
    assert make_short._cap_body_words(lines, budget=48) == lines


def test_cap_handles_tiny_input():
    assert make_short._cap_body_words([], budget=48) == []
    assert make_short._cap_body_words(["only one line"], budget=48) == ["only one line"]
