"""Thumbnail hook derivation — must not mangle non-Latin scripts.

Devanagari vowel signs (matras) and Arabic diacritics are Unicode marks, not alphanumerics,
so a naive `[^\\W_]+` word split tears a word apart at every mark: हनुमान -> "हन म न".
"""

import copy_style


def test_english_title_keeps_the_strongest_content_words():
    assert copy_style.thumb_text_from_title("How Napoleon Conquered Europe") == (
        "NAPOLEON CONQUERED EUROPE"
    )


def test_devanagari_word_survives_intact():
    """The matras in हनुमान (ु and ा) must not split the word."""
    assert copy_style.thumb_text_from_title("हनुमान चालीसा") == "हनुमान चालीसा"


def test_devanagari_longer_title_is_not_shredded():
    out = copy_style.thumb_text_from_title("श्री हनुमान चालीसा पाठ")
    assert "हनुमान" in out
    # Three words max, and every one is a real word rather than a fragment.
    assert all(len(w) >= 2 for w in out.split())


def test_arabic_diacritics_survive_intact():
    """Fatha/sukun/shadda are marks too — they must not split the word."""
    assert "الْحَمْدُ" in copy_style.thumb_text_from_title("الْحَمْدُ لِلَّهِ رَبِّ")


def test_english_behaviour_is_unchanged_by_the_mark_fix():
    """An apostrophe still separates tokens, and the 's' is dropped by the length filter."""
    assert copy_style.thumb_text_from_title("Napoleon's Greatest Victory!") == (
        "NAPOLEON GREATEST VICTORY"
    )


def test_empty_title():
    assert copy_style.thumb_text_from_title("") == ""


def test_title_guidance_carries_no_copyable_example_title():
    """The local model pastes example titles verbatim.

    A run on 2026-08-07 emitted "Amazon vs Walmart: Who Really Wins?" as the title of a script
    about Walmart shrinkflation that never mentioned Amazon — the example, copied whole. The
    guidance must teach shape via placeholders, not supply a ready-made headline.
    """
    for copyable in (
        "Amazon vs Walmart: Who Really Wins?",
        "Walmart Just Cut Prices on 7,000 Items",
        "Why Walmart Is Killing Self-Checkout",
    ):
        assert copyable not in copy_style.TITLE_GUIDANCE


def test_title_guidance_requires_the_title_to_match_the_script():
    assert "MUST describe what THIS script actually says" in copy_style.TITLE_GUIDANCE
