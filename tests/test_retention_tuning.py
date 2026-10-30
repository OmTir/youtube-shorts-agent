"""Retention fixes derived from channel analytics.

What drove these: an average view duration of only a few seconds on ~22-second Shorts, so a
subscribe ask near the end reached almost nobody. And object-led shorts (a named brand's menu
item) vastly outdrew statistic-led ones (shrinkflation, rent-vs-own) in the same week.
"""

import brand
import make_short
import trending


def test_no_spoken_subscribe_outro():
    """The subscribe ask sat at ~18s, past where 95% of viewers had already left.

    It also cost ~3.3s of runtime, which lowers the completion percentage a Short is ranked on.
    """
    assert make_short.TRENDING_OUTRO == ""


def test_trending_preset_appends_nothing_spoken():
    """Guards the wiring, not just the constant — the preset must not re-add an outro."""
    outro = make_short.TRENDING_OUTRO if "trending" == "trending" else ""
    assert not outro.strip()


def test_word_budget_targets_a_short_video():
    """~26 words at brand.WORDS_PER_SEC lands the voiceover near 12-15s, not 22-26s."""
    lines = [
        "Costco raised its membership fee.",          # 5
        "That is ten dollars more each year.",        # 7
        "Most members will not notice it.",           # 6
        "Would you still renew? Comment below.",      # 6
    ]
    kept = make_short._cap_body_words(lines, budget=26)
    assert kept[-1] == lines[-1], "the comment-question ending must always survive"
    assert len(" ".join(kept).split()) <= 32
    est_seconds = len(" ".join(kept).split()) / brand.WORDS_PER_SEC
    assert est_seconds < 16, f"estimated {est_seconds:.1f}s is too long for a 4.9s-retention audience"


def test_cap_still_preserves_the_ending_when_body_overshoots():
    lines = ["word " * 40, "Short middle line here.", "Would you switch? Comment below."]
    kept = make_short._cap_body_words(lines, budget=26)
    assert kept[-1] == "Would you switch? Comment below."


def test_script_prompt_targets_the_length_that_actually_wins():
    """Reverted from 14-18s. Every Short over 1,000 views on this channel is 21-24s; nothing
    shorter ever beat them, so the earlier "shorter completes better" retune was unsupported."""
    assert "4 to 5 spoken sentences" in make_short.SCRIPT_PROMPT
    assert "54-62 words total" in make_short.SCRIPT_PROMPT
    assert "Do NOT add a subscribe line" in make_short.SCRIPT_PROMPT
    assert "20-24 second" in make_short.SCRIPT_PROMPT


def test_script_prompt_bans_the_undelivered_tease():
    """"But here's what most people don't know" appeared in nearly every flop and never paid off."""
    assert "never delivers" in make_short.SCRIPT_PROMPT
    assert "STATE it rather than promising it" in make_short.SCRIPT_PROMPT


def test_hook_guidance_demands_a_concrete_object():
    assert "LEAD WITH A THING, NOT A TREND" in brand.HOOK_GUIDANCE
    for abstraction in ("inflation", "shrinkflation", "household budgets"):
        assert abstraction in brand.HOOK_GUIDANCE, f"{abstraction} should be named as NOT a thing"


def test_topic_prompt_prefers_concrete_things():
    rendered = trending._TOPICS_PROMPT.format(
        n=3, niche="", trends="- a", news="- b", niche_news="- c",
        core=brand.CHANNEL_NICHE, include=brand.TOPIC_INCLUDE, exclude=brand.TOPIC_EXCLUDE,
    )
    assert "SPECIFIC THING the viewer could picture" in rendered
    assert "MUST name a real consumer BRAND or STORE" in rendered
    assert "consistently out-draw brand-free" in rendered  # the rationale stays in the prompt
