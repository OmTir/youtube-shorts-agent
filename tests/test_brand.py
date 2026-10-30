"""Brand-kit editorial guidance — the constants that decide what every video opens with.

These are prompt fragments injected into `str.format(...)` templates (see `make_short.SCRIPT_PROMPT`
and `trending._TOPICS_PROMPT`), so they must stay brace-free, and the hook rules must be concrete
enough that a small local model can actually follow them.
"""

import brand

# The wind-up openers a small model reaches for by default. Each one burns the whole
# first-2-seconds retention window before saying anything, so the prompt must name and ban them.
BANNED_OPENERS = [
    "You won't believe",
    "Did you know",
    "Imagine",
    "Here's the thing",
    "Let me tell you",
    "In this video",
    "Have you ever",
]

PROMPT_FRAGMENTS = [
    "HOOK_GUIDANCE",
    "CHANNEL_NICHE",
    "TOPIC_INCLUDE",
    "TOPIC_EXCLUDE",
]


def test_hook_guidance_names_every_banned_opener():
    """An abstract 'write a scroll-stopping hook' is not enough — the banlist must be explicit."""
    for opener in BANNED_OPENERS:
        assert opener.lower() in brand.HOOK_GUIDANCE.lower(), f"hook prompt does not ban {opener!r}"


def test_hook_guidance_states_a_hard_word_cap():
    assert "12 words" in brand.HOOK_GUIDANCE


def test_hook_guidance_carries_worked_examples():
    """TITLE_GUIDANCE works because it shows examples; the hook prompt needs the same."""
    assert brand.HOOK_GUIDANCE.count('"') >= 6  # at least three quoted example hooks


def test_prompt_fragments_are_brace_free():
    """These get injected into str.format templates — a stray brace raises at render time."""
    for name in PROMPT_FRAGMENTS:
        value = getattr(brand, name)
        assert value.strip(), f"{name} is empty"
        assert "{" not in value and "}" not in value, f"{name} contains a brace"


def test_niche_fallback_topics_are_usable():
    """The degraded path must still yield on-niche topics, not a generic 'US news today'."""
    assert len(brand.NICHE_FALLBACK_TOPICS) >= 3
    for topic in brand.NICHE_FALLBACK_TOPICS:
        assert topic.strip()
        assert "news today" not in topic.lower()
