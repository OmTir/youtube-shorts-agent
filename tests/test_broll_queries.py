"""Country-ambiguous stock queries (e.g. "money") make Pexels return foreign footage — a U.S.
inflation script pulled Philippine pesos. `make_short._specify_broll_queries` qualifies bare
currency terms for English/U.S. content so the b-roll matches context.
"""

import make_short


def test_bare_money_terms_get_qualified():
    got = make_short._specify_broll_queries(["money", "cash on a table", "counting dollars"], "en")
    assert got == ["american money", "american cash on a table", "american counting dollars"]


def test_already_qualified_queries_are_untouched():
    q = ["us dollar bills", "american cash", "indian rupees", "euro banknotes"]
    assert make_short._specify_broll_queries(q, "en") == q


def test_non_money_queries_are_untouched():
    q = ["city skyline timelapse", "neon server room", "slow motion coffee pour"]
    assert make_short._specify_broll_queries(q, "en") == q


def test_non_english_content_is_left_alone():
    # A Hindi video's imagery shouldn't be forced to American currency.
    assert make_short._specify_broll_queries(["money"], "hi") == ["money"]
