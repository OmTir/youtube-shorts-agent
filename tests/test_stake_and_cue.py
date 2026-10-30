"""Fixes from a channel-analytics review.

Three findings drove these:
  * Stake framing wins. Titles that put the viewer's own thing at stake ("Your Favorite Costco
    Items Could Disappear") out-draw neutral announcements ("Fall Fast Food Is Here").
  * Subscribers barely moved. The spoken outro was removed and nothing replaced it, so the ask
    now renders on screen inside the ~5s an average viewer actually stays.
  * Every published Short was 21-24s despite the pipeline being retuned to 14-18s: the verbatim
    --script path never applied the word budget.
"""

from pathlib import Path

import brand
import captions_overlay as cap
import copy_style
import make_short


# --- 1. stake framing ------------------------------------------------------ #

def test_hook_guidance_demands_viewer_stake():
    assert "PUT THE VIEWER'S OWN THING AT STAKE" in brand.HOOK_GUIDANCE
    assert "Neutral announcements die" in brand.HOOK_GUIDANCE


def test_hook_guidance_bans_bare_announcements():
    assert "Never open with a bare announcement" in brand.HOOK_GUIDANCE


def test_title_guidance_demands_viewer_stake():
    assert "PUT THE VIEWER'S OWN THING AT STAKE" in copy_style.TITLE_GUIDANCE
    assert "merely announces something exists" in copy_style.TITLE_GUIDANCE


def test_stake_guidance_stays_brace_free():
    """Both strings are injected into str.format templates."""
    for text in (brand.HOOK_GUIDANCE, copy_style.TITLE_GUIDANCE):
        assert "{" not in text and "}" not in text


# --- 2. subscribe cue ------------------------------------------------------ #

def test_subscribe_cue_lands_inside_the_average_view(tmp_path: Path):
    cue = cap.build_subscribe_cue(tmp_path, "t", duration=15.0)
    assert cue is not None
    assert cue.start < 5.0, "the ask must appear while the average ~5s viewer is still watching"
    assert cue.end <= 15.0
    assert (tmp_path / cue.name).exists()


def test_subscribe_cue_sits_clear_of_the_bottom_captions(tmp_path: Path):
    cue = cap.build_subscribe_cue(tmp_path, "t", duration=15.0)
    caption_top = cap.VIDEO_H - cap.BOTTOM_MARGIN - 200  # generous caption block allowance
    assert cue.y < caption_top, "cue must not overlap the caption band"


def test_subscribe_cue_is_clipped_to_a_very_short_video(tmp_path: Path):
    cue = cap.build_subscribe_cue(tmp_path, "t", duration=2.0)
    assert cue is not None and cue.end <= 2.0 and cue.end > cue.start


def test_subscribe_cue_disabled_when_blank(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(brand, "SUBSCRIBE_CUE_TEXT", "")
    assert cap.build_subscribe_cue(tmp_path, "t", duration=15.0) is None


def test_subscribe_cue_none_when_window_is_past_the_clip(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(brand, "SUBSCRIBE_CUE_START", 9.0)
    assert cap.build_subscribe_cue(tmp_path, "t", duration=1.0) is None


def test_no_spoken_subscribe_line_remains():
    """The cue replaces the outro; it must not come back as spoken runtime."""
    assert make_short.TRENDING_OUTRO == ""


# --- 3. verbatim length cap ------------------------------------------------ #

_LONG = "\n".join([
    "Beef prices are soaring and busting grocery budgets everywhere this year.",
    "And gas spikes were not the only reason those prices rose again.",
    "Walmart, Aldi, Target, and Costco all charge very different prices.",
    "But your Thanksgiving feast will actually cost quite a bit less.",
    "Shoppers are switching stores more often than they did last year.",
    "Store brands now match the national labels on quality for far less.",
    "Where do you find the best prices? Comment below.",
])


def _fake_listing(monkeypatch):
    monkeypatch.setattr(make_short, "derive_listing", lambda *a, **k: {
        "title": "T", "description": "D", "hashtags": ["x"], "broll_queries": ["us store"],
        "thumb_text": "HOOK",
    })


def test_verbatim_script_is_capped(monkeypatch):
    """Note build_script splits on sentence boundaries, so line counts are compared, not guessed."""
    _fake_listing(monkeypatch)
    uncapped = make_short.build_script(_LONG, "T", ["us store"], "en", cap_words=None)
    capped = make_short.build_script(_LONG, "T", ["us store"], "en",
                                     cap_words=make_short.SCRIPT_WORD_BUDGET)
    assert len(capped["script_lines"]) < len(uncapped["script_lines"]), "must be trimmed"
    # The closing line always survives the trim.
    assert capped["script_lines"][-1] == uncapped["script_lines"][-1]
    # The budget bounds the BODY blocks; the closing question block is always kept on top of it.
    # What matters downstream is the resulting runtime, so assert on that.
    words = len(" ".join(capped["script_lines"]).split())
    est_seconds = words / brand.WORDS_PER_SEC
    assert est_seconds < 26, f"capped script still estimates {est_seconds:.1f}s"


def test_cap_keeps_the_question_not_just_comment_below(monkeypatch):
    """Regression: capping after the sentence split kept a bare "Comment below." and binned the
    question, destroying the comment prompt. The trim unit must be the author's line."""
    _fake_listing(monkeypatch)
    script = (
        "Your favorite Costco items could disappear from shelves.\n"
        "Costco rotates its stock, so a product you rely on can vanish without warning.\n"
        "And gas spikes were not the only reason grocery prices rose this year.\n"
        "Walmart, Aldi, Target, and Costco all charge different prices.\n"
        "Which item would you miss most? Comment below."
    )
    data = make_short.build_script(script, "T", ["us store"], "en",
                                   cap_words=make_short.SCRIPT_WORD_BUDGET)
    narration = " ".join(data["script_lines"])
    assert "Which item would you miss most?" in narration, "the question must survive the trim"
    assert data["script_lines"][-1] == "Comment below."


def test_full_length_keeps_the_script_verbatim(monkeypatch):
    _fake_listing(monkeypatch)
    data = make_short.build_script(_LONG, "T", ["us store"], "en", cap_words=None)
    # Every supplied sentence survives (sentence-split, so >= the 5 input lines).
    assert len(data["script_lines"]) >= 5
    assert "Thanksgiving" in " ".join(data["script_lines"])


def test_budget_matches_the_measured_length_that_wins():
    """Calibrated against published Shorts: 59-65 words ran 20.7-23.7s (2.67-2.85 w/s).

    The budget covers the BODY; a ~9-word closing question is always kept on top of it.
    """
    total_words = make_short.SCRIPT_WORD_BUDGET + 9
    est = total_words / brand.WORDS_PER_SEC
    assert 19 < est < 25, f"{est:.1f}s is outside the measured 21-24s winning band"


# --- 4. series badge (format recognition) ---------------------------------- #

SAMPLE_BADGE = "YOUR CHANNEL · TOPIC"  # the badge is off by default; these tests enable it


def test_series_badge_runs_the_whole_clip(tmp_path: Path, monkeypatch):
    """Its job is cross-video recognition, so it cannot be a brief flash."""
    monkeypatch.setattr(brand, "SERIES_BADGE_TEXT", SAMPLE_BADGE)
    badge = cap.build_series_badge(tmp_path, "t", duration=22.0)
    assert badge is not None
    assert badge.start == 0.0 and badge.end == 22.0
    assert (tmp_path / badge.name).exists()


def test_series_badge_does_not_collide_with_the_subscribe_cue(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(brand, "SERIES_BADGE_TEXT", SAMPLE_BADGE)
    badge = cap.build_series_badge(tmp_path, "t", duration=22.0)
    cue = cap.build_subscribe_cue(tmp_path, "t", duration=22.0)
    from PIL import Image
    badge_h = Image.open(tmp_path / badge.name).size[1]
    assert badge.y + badge_h <= cue.y, "badge must sit clear of the subscribe chip"


def test_series_badge_sits_clear_of_the_captions(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(brand, "SERIES_BADGE_TEXT", SAMPLE_BADGE)
    badge = cap.build_series_badge(tmp_path, "t", duration=22.0)
    assert badge.y < cap.VIDEO_H - cap.BOTTOM_MARGIN - 200


def test_series_badge_disabled_when_blank(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(brand, "SERIES_BADGE_TEXT", "")
    assert cap.build_series_badge(tmp_path, "t", duration=22.0) is None


def test_series_badge_none_for_zero_duration(tmp_path: Path):
    assert cap.build_series_badge(tmp_path, "t", duration=0.0) is None


# --- 5. closing question is guaranteed, not hoped for ---------------------- #

def test_stranded_question_is_moved_to_the_end():
    """Real output: the question landed third of four, so the Short closed on a statement."""
    lines = [
        "Publix is cutting its popular BOGO deals in Florida.",
        "That means you'll pay full price instead of two for one.",
        "But what does that mean for your wallet?",
        "Floridians are already feeling the pinch on grocery bills.",
    ]
    out = make_short._ensure_question_last(lines)
    assert out[-1] == "But what does that mean for your wallet?"
    assert len(out) == len(lines) and set(out) == set(lines), "lossless reorder"


def test_question_already_last_is_untouched():
    lines = ["A fact.", "Another fact.", "Would you switch? Comment below."]
    assert make_short._ensure_question_last(lines) == lines


def test_no_question_anywhere_is_left_alone():
    lines = ["A fact.", "Another fact."]
    assert make_short._ensure_question_last(lines) == lines


def test_title_guidance_bans_clickbait_openers():
    import copy_style
    for banned in ("You Won't Believe", "Did You Know", "The Answer Might Surprise You"):
        assert banned in copy_style.TITLE_GUIDANCE
