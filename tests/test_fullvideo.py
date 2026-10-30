"""Lyrics parsing and even-split timing for the full-length video pipeline.

These are the pure functions in `make_fullvideo` — everything that decides *what text appears
when*. The media stages are ffmpeg subprocess work and are covered by running the pipeline.
"""

import make_fullvideo as mf

# A cut-down Hanuman Chalisa in the shape a Suno lyric sheet actually arrives in:
# structure tags, a two-line doha, blank-line stanza breaks.
CHALISA = """[Intro: Doha]
Shri Guru Charan Saroj Raj, Nij Man Mukur Sudhar
Barnau Raghuvar Bimal Jasu, Jo Dayak Phal Char

[Chorus]
Jai Hanuman Gyan Gun Sagar
Jai Kapish Tihun Lok Ujagar

[Verse 1]
Ram Doot Atulit Bal Dhama
Anjani Putra Pavan Sut Nama
Mahabir Bikram Bajrangi
Kumati Nivar Sumati Ke Sangi
"""


def test_parse_verses_drops_structure_tags():
    cards = mf.parse_verses(CHALISA)
    joined = "\n".join(cards)
    assert (
        "[Intro" not in joined
        and "[Chorus]" not in joined
        and "[Verse 1]" not in joined
    )
    assert cards[0].startswith("Shri Guru Charan")


def test_parse_verses_groups_into_couplets():
    cards = mf.parse_verses(CHALISA, lines_per_card=2)
    # 2 doha lines + 2 chorus lines + 4 verse lines = 8 lines -> 4 couplets.
    assert len(cards) == 4
    assert cards[1] == "Jai Hanuman Gyan Gun Sagar\nJai Kapish Tihun Lok Ujagar"
    assert cards[3] == "Mahabir Bikram Bajrangi\nKumati Nivar Sumati Ke Sangi"


def test_parse_verses_never_merges_across_a_stanza_break():
    """A 3-line stanza with lines_per_card=2 must not pull the next stanza's first line in."""
    cards = mf.parse_verses("a\nb\nc\n\nd\ne\n", lines_per_card=2)
    assert cards == ["a\nb", "c", "d\ne"]


def test_parse_verses_one_line_per_card():
    cards = mf.parse_verses(CHALISA, lines_per_card=1)
    assert len(cards) == 8
    assert all("\n" not in c for c in cards)


def test_parse_verses_empty_input():
    assert mf.parse_verses("") == []
    assert mf.parse_verses("[Intro]\n[Chorus]\n") == []


def test_plan_timings_splits_evenly_and_is_gapless():
    cards = ["one", "two", "three", "four"]
    lines = mf.plan_timings(cards, duration=120.0)
    assert len(lines) == 4
    assert lines[0][1] == 0.0
    assert lines[-1][2] == 120.0
    for (_, _, end), (_, start, _) in zip(lines, lines[1:]):
        assert end == start  # no gaps, no overlaps


def test_plan_timings_honours_lead_and_tail():
    lines = mf.plan_timings(["a", "b"], duration=100.0, lead=10.0, tail=20.0)
    assert lines[0][1] == 10.0  # starts after the instrumental intro
    assert lines[-1][2] == 80.0  # ends before the outro
    assert lines[0][2] - lines[0][1] == 35.0


def test_plan_timings_ignores_impossible_lead_and_tail():
    """lead + tail >= duration would give a zero/negative window — fall back to the full track."""
    lines = mf.plan_timings(["a", "b"], duration=60.0, lead=40.0, tail=40.0)
    assert lines[0][1] == 0.0
    assert lines[-1][2] == 60.0


def test_plan_timings_degenerate_inputs():
    assert mf.plan_timings([], 100.0) == []
    assert mf.plan_timings(["a"], 0.0) == []


def test_image_count_scales_with_duration_and_clamps():
    assert mf.image_count(30.0) == mf.MIN_IMAGES  # short track -> floor
    assert mf.image_count(9 * 60.0) == 12  # 540s / 45s
    assert mf.image_count(60 * 60.0) == mf.MAX_IMAGES  # long track -> ceiling


def test_clean_hashtags_normalizes_and_dedupes():
    assert mf.clean_hashtags(["hanuman", "#bhakti", " Chalisa "]) == [
        "#hanuman",
        "#bhakti",
        "#Chalisa",
    ]
    assert mf.clean_hashtags(["hanuman", "#hanuman", "HANUMAN"]) == ["#hanuman"]
    assert mf.clean_hashtags([]) == []


def test_clean_hashtags_never_adds_shorts_tags():
    """A 16:9 long-form upload must not be tagged as a Short."""
    tags = mf.clean_hashtags(["bhakti"])
    assert tags == ["#bhakti"]
    assert not any("short" in t.lower() for t in tags)


def test_image_prompts_are_distinct_and_carry_the_theme():
    prompts = mf.image_prompts("Lord Hanuman, devotional art", 6)
    assert len(prompts) == 6
    assert len(set(prompts)) == 6
    assert all(p.startswith("Lord Hanuman, devotional art") for p in prompts)
