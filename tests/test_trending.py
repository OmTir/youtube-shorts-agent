"""Deterministic parsing for the trending topic-sourcer (no network in these tests)."""

import brand
import trending

_SAMPLE_RSS = """<?xml version="1.0"?>
<rss version="2.0"><channel>
  <title>Top stories - Google News</title>
  <item><title>Fed holds interest rates steady - The Washington Post</title></item>
  <item><title>New AI model breaks benchmark records - The Verge</title></item>
  <item><title>Single word</title></item>
</channel></rss>"""


def test_item_titles_parses_items_and_skips_channel_title():
    titles = trending._item_titles(_SAMPLE_RSS)
    assert titles == [
        "Fed holds interest rates steady - The Washington Post",
        "New AI model breaks benchmark records - The Verge",
        "Single word",
    ]


def test_item_titles_on_garbage_is_empty():
    assert trending._item_titles("not xml at all") == []
    assert trending._item_titles("") == []


def test_clean_headline_strips_publisher_suffix():
    assert trending._clean_headline("Fed holds rates steady - The Washington Post") == (
        "Fed holds rates steady"
    )
    assert trending._clean_headline("New AI model breaks records - The Verge") == (
        "New AI model breaks records"
    )
    # No " - Publisher" suffix -> unchanged.
    assert trending._clean_headline("A plain headline") == "A plain headline"


def test_pick_topics_dedupes_and_caps(monkeypatch):
    import make_short

    monkeypatch.setattr(trending, "fetch_niche_news", lambda *a, **k: ["on-subject headline"])
    monkeypatch.setattr(trending, "fetch_trends", lambda *a, **k: ["t1"])
    monkeypatch.setattr(trending, "fetch_news", lambda *a, **k: ["n1"])
    monkeypatch.setattr(
        make_short,
        "_ollama_generate",
        lambda *a, **k: {"topics": ["Topic A", "topic a", "Topic B", "Topic C"]},
    )
    # 'topic a' is a case-insensitive dup of 'Topic A'; result deduped and capped at n=3.
    assert trending.pick_trending_topics("AI", n=3) == ["Topic A", "Topic B", "Topic C"]


def test_pick_topics_falls_back_to_headlines_when_llm_down(monkeypatch):
    import make_short

    monkeypatch.setattr(trending, "fetch_niche_news", lambda *a, **k: [])
    monkeypatch.setattr(trending, "fetch_trends", lambda *a, **k: [])
    monkeypatch.setattr(
        trending, "fetch_news", lambda *a, **k: ["Headline one", "Headline two", "Headline three", "x"]
    )
    monkeypatch.setattr(make_short, "_ollama_generate", lambda *a, **k: None)  # LLM unavailable
    assert trending.pick_trending_topics("", n=3) == [
        "Headline one",
        "Headline two",
        "Headline three",
    ]


def test_everything_down_falls_back_to_the_channel_niche(monkeypatch):
    """Feeds unreachable AND the LLM down must still yield an ON-NICHE topic.

    The old chain ended at f"{niche or 'US'} news today" — off-niche by construction, which is
    exactly what stops YouTube from building a stable topic profile for the channel.
    """
    import make_short

    monkeypatch.setattr(trending, "_fetch", lambda *a, **k: "")  # every feed dead
    monkeypatch.setattr(make_short, "_ollama_generate", lambda *a, **k: None)

    topics = trending.pick_trending_topics("", n=3)
    assert topics, "the fallback chain must never return an empty list"
    assert all(t in brand.NICHE_FALLBACK_TOPICS for t in topics)
    assert not any("news today" in t.lower() for t in topics)


def test_topics_prompt_renders_with_the_niche_policy_injected():
    """The policy fragments must survive str.format without raising on a stray brace."""
    rendered = trending._TOPICS_PROMPT.format(
        n=3, niche="", trends="- a", news="- b", niche_news="- c",
        core=brand.CHANNEL_NICHE, include=brand.TOPIC_INCLUDE, exclude=brand.TOPIC_EXCLUDE,
    )
    assert brand.CHANNEL_NICHE in rendered
    assert brand.TOPIC_EXCLUDE in rendered
