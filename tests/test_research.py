"""News-grounding: the facts block and the topic-scoped news fetch (deterministic parts)."""

import make_short
import trending


def test_facts_block_empty_when_no_headlines():
    assert make_short._facts_block([]) == ""
    assert make_short._facts_block(["", "   "]) == ""


def test_facts_block_lists_headlines_with_grounding_instruction():
    block = make_short._facts_block(["Walmart cut 7,200 prices", "Gas prices fell in June"])
    assert "CURRENT FACTS" in block
    assert "do NOT invent" in block
    assert "- Walmart cut 7,200 prices" in block
    assert "- Gas prices fell in June" in block


def test_facts_block_caps_at_eight():
    block = make_short._facts_block([f"headline {i}" for i in range(20)])
    assert block.count("\n- ") == 8


def test_fetch_news_for_empty_query_is_no_network():
    assert trending.fetch_news_for("") == []
    assert trending.fetch_news_for("   ") == []
