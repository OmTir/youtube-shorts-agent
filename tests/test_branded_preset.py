"""Trending packaging is HOOK-FIRST and has NO spoken bookends at either end.

The hook owns the first ~3s. There is no branded intro, and as of the 16 Jul - 12 Aug 2026
analytics review there is no branded outro either: average view duration was 4.9s on ~22s Shorts,
so a subscribe line at ~18s reached almost nobody while costing ~3.3s of runtime. The video now
ends on the script's own comment-question.
"""

import make_short

# A script comfortably over the expansion threshold, so write_script uses it as-is.
_FIXED = {
    "title": "Test Topic",
    "script": [
        "The first informative point explains the situation clearly for a general audience.",
        "The second point adds a concrete detail that helps people understand the impact today.",
        "The third point wraps up what this actually means for everyday Americans right now.",
    ],
    "description": "A description.",
    "hashtags": ["news"],
    "broll_queries": ["us economy"],
    "thumb_text": "HOOK",
}


def test_trending_adds_no_spoken_bookends(monkeypatch):
    monkeypatch.setattr(make_short, "ollama_json", lambda *a, **k: dict(_FIXED))
    data = make_short.write_script("Test Topic", "en", outro=make_short.TRENDING_OUTRO)
    # Opens on the script's own content — no branded intro.
    assert data["script_lines"][0] == _FIXED["script"][0]
    # Ends on the script's own last line — no subscribe ask tacked on.
    assert data["script_lines"][-1] == _FIXED["script"][-1]
    assert "Subscribe" not in data["narration"]
    assert all(line.strip() for line in data["script_lines"]), "no empty line from the dropped outro"


def test_no_preset_leaves_script_unbookended(monkeypatch):
    monkeypatch.setattr(make_short, "ollama_json", lambda *a, **k: dict(_FIXED))
    data = make_short.write_script("Test Topic", "en")  # no outro/hook
    assert make_short.TRENDING_OUTRO not in data["script_lines"]
    assert data["script_lines"][0] == _FIXED["script"][0]


def test_custom_hook_is_the_first_line_in_create_mode(monkeypatch):
    monkeypatch.setattr(make_short, "ollama_json", lambda *a, **k: dict(_FIXED))
    hook = "This tiny business trick made Costco billions..."
    data = make_short.write_script("Costco", "en", hook=hook)
    assert data["script_lines"][0] == hook
    assert data["narration"].startswith(hook)
    assert make_short.TRENDING_OUTRO not in data["script_lines"]


def test_trending_order_is_hook_then_body_ending_on_the_question(monkeypatch):
    monkeypatch.setattr(make_short, "ollama_json", lambda *a, **k: dict(_FIXED))
    hook = "Almost nobody knows this Costco secret..."
    data = make_short.write_script("Costco", "en", outro=make_short.TRENDING_OUTRO, hook=hook)
    lines = data["script_lines"]
    assert lines[0] == hook  # HOOK opens the video (first ~3s)
    assert lines[1] == _FIXED["script"][0]  # then the AI body
    assert lines[-1] == _FIXED["script"][-1]  # ends on the script's own line, nothing appended
