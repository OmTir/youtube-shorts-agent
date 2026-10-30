"""The factual gate, driven by the four fabrications this pipeline actually produced.

Every FAIL case below is a real hook/title the local model emitted on 2026-08-07, together with
the real headlines it was given. Every one names a company or states a figure that appears in no
source. The PASS case is the one script from that batch that was sound.
"""

import fact_gate

# The real sourced headlines for "What Does Shrinkflation Mean for Your Grocery Bill?" — the run
# that produced a publishable short.
SHRINKFLATION_FACTS = """
- Your grocery bill is rising. Your food packages are shrinking
- Americans Are Paying Nearly $800 More Per Year For The Same Groceries — 'Shrinkflation' Is Quietly Driving It
- Grocery scam? Why you're paying more for less at Walmart and Target - US shrinkflation explained
- Shrinkflation: 10 products getting smaller — but not cheaper
- Shrinkflation backfires: Brands risk customer loyalty in cost-saving strategy
"""

# The real headlines returned for the rental-car topic: the Fed, credit cards, NY car insurance.
# The model answered with "Avis is quietly adding a $10 daily fee to every rental."
RENTAL_FACTS = """
- The Fed quietly altered its March inflation forecast — and it points to more pain for Americans
- Best Credit Cards for US Travel: Save on Fees
- NY's car insurance system is quietly bleeding families dry
"""

GAS_FACTS = """
- Gas prices could remain high this fall even if crude prices stabilize. Here's why
- When will gas prices go down? Gas is back above $4 per gallon.
- High Gas Costs May Linger After U.S.-Iran Deal
- US Drivers Are Staying Away From Premium Gas Due To High Prices
- Oil demand is falling, and crude prices are down. But here's why gasoline, diesel are still costly
- Michigan gas prices fall, remain above U.S. average
"""


def test_the_walmart_hook_that_worked_passes():
    """Walmart is named in the sources, and the hook states no figure — this one shipped."""
    report = fact_gate.check(
        "Walmart is quietly shrinking its product sizes.",
        "Walmart Just Shrunk Its Product",
        SHRINKFLATION_FACTS,
        topic="What Does Shrinkflation Mean for Your Grocery Bill?",
    )
    assert report.ok, report.summary()


def test_invented_avis_fee_is_caught():
    report = fact_gate.check(
        "Avis is quietly adding a $10 daily fee to every rental.",
        "Rental Car Fees Hidden in Your Bill",
        RENTAL_FACTS,
        topic="Rental car fees that quietly inflate your final bill",
    )
    assert not report.ok
    assert "Avis" in report.unsupported_entities
    assert "10" in report.unsupported_numbers


def test_invented_shell_is_caught():
    report = fact_gate.check(
        "Shell is quietly raising its fuel prices again.",
        "Gas Prices Won't Fall Until Oil Demand Cools",
        GAS_FACTS,
        topic="Why gas prices are staying high for US drivers this fall",
    )
    assert not report.ok
    assert "Shell" in report.unsupported_entities


def test_wrong_costco_figure_is_caught():
    """Costco is grounded, but "$60" and "7%" and "$800" are not — the fee rose $60 -> $65."""
    report = fact_gate.check(
        "Costco just raised its annual membership fee by $60.",
        "Costco Just Raised Its Membership Fee By $60",
        "- Everything you need to know about Costco memberships, including recently increased fees",
        topic="What Costco's membership fee increase costs the average shopper",
    )
    assert not report.ok
    assert "Costco" not in report.unsupported_entities  # grounded by topic and facts
    assert "60" in report.unsupported_numbers


def test_a_number_does_not_match_a_longer_number():
    """7 must not be considered supported by a source that only says 7,000."""
    report = fact_gate.check("Prices rose 7 percent.", "T", "- Walmart shrank 7,000 products", "")
    assert "7" in report.unsupported_numbers


def test_precision_beyond_the_source_is_unsupported():
    """A source saying "above $4" does not support a hook claiming "$4.50"."""
    report = fact_gate.check("Gas just hit $4.50 a gallon.", "T", GAS_FACTS, "")
    assert "4.50" in report.unsupported_numbers


def test_sentence_starters_are_not_treated_as_entities():
    assert fact_gate.entities_in("That means Americans are paying more every year.") == []
    assert fact_gate.entities_in("But here's what most people don't know.") == []


def test_ambiguous_brands_are_still_treated_as_entities():
    """Target/Shell/Apple are common words AND real brands — they must require grounding."""
    for brand_name in ("Target", "Shell", "Apple", "Visa"):
        assert brand_name in fact_gate.entities_in(f"{brand_name} is raising prices.")


def test_title_case_verbs_are_not_mistaken_for_brands():
    """Titles are Title Case, so every word is capitalised — "Shrunk" is not a company."""
    report = fact_gate.check(
        "Walmart is quietly shrinking its product sizes.",
        "Walmart Just Shrunk Its Product Sizes Again",
        SHRINKFLATION_FACTS,
        topic="shrinkflation",
    )
    assert report.ok, report.summary()


def test_a_false_figure_in_the_title_is_still_caught():
    """Entity checking skips the title, but number checking must not — this was the worst case."""
    report = fact_gate.check(
        "Costco raised its membership fee.",
        "Costco Just Raised Its Membership Fee By $60",
        "- Costco memberships, including recently increased fees",
        topic="Costco membership fee increase",
    )
    assert "60" in report.unsupported_numbers


def test_invention_in_a_later_line_is_caught():
    """With the hook gated, the model moved the invented figure to line 2 — it must still fail.

    Real output: the hook's "$4 per gallon" IS sourced, but "$1.50 bump" is not.
    """
    report = fact_gate.check(
        [
            "Pump prices stay above $4 per gallon nationwide.",
            "That's a $1.50 bump from last year's summer average.",
            "But what's behind the surge in fuel costs?",
        ],
        "Why Gas Prices Won't Fall This Fall",
        GAS_FACTS,
        topic="Why gas prices are staying high for US drivers this fall",
    )
    assert not report.ok
    assert "1.50" in report.unsupported_numbers
    assert "4" not in report.unsupported_numbers  # the sourced figure is left alone


def test_invented_brand_in_a_later_line_is_caught():
    report = fact_gate.check(
        ["Gas prices are climbing again.", "Shell raised its pump prices this week."],
        "Gas Prices Climb",
        GAS_FACTS,
        topic="gas prices",
    )
    assert "Shell" in report.unsupported_entities


def test_a_priced_claim_needs_a_priced_source():
    """A "$63 taco meal" shipped because a bare "63" sat in an unrelated headline.

    A dollar claim must be matched by a dollar figure, not by any stray occurrence of the digits.
    """
    report = fact_gate.check(
        ["A $63 fast food taco meal is the new normal."],
        "Taco Meal Costs",
        "- Fast food prices rose 63 percent for some items since 2019",
        topic="fast food meal costs",
    )
    assert "63" in report.unsupported_numbers


def test_a_priced_claim_is_supported_by_a_real_price():
    report = fact_gate.check(
        ["Gas just went above $4 a gallon."], "Gas Prices", GAS_FACTS, topic="gas prices"
    )
    assert "4" not in report.unsupported_numbers


def test_a_percentage_needs_a_percentage_source():
    report = fact_gate.check(
        ["Prices climbed 11% this year."], "Prices Climb", "- Costs rose by 11 dollars", topic="x"
    )
    assert "11" in report.unsupported_numbers


def test_percent_matches_the_word_percent():
    report = fact_gate.check(
        ["Prices climbed 11% this year."], "Prices Climb", "- Costs rose 11 percent", topic="x"
    )
    assert "11" not in report.unsupported_numbers


def test_fabricated_first_person_experience_is_caught():
    """Real output, twice: the channel claiming it ran a shopping experiment it never ran."""
    for line in (
        "But what about Amazon? I took my list there too.",
        "By comparing prices on a single grocery list, we found the cheapest store.",
    ):
        report = fact_gate.check([line], "Grocery Comparison", "- a reporter compared three stores", "")
        assert not report.ok
        assert report.first_person, f"missed first-person in {line!r}"


def test_object_and_possessive_pronouns_are_not_flagged():
    """"Costing us money" is idiomatic, not a claim that the channel did something."""
    report = fact_gate.check(
        ["Rising beef prices are costing families money.", "Check your own grocery receipt."],
        "Beef Prices",
        "- Rising beef prices are costing families money",
        topic="beef prices",
    )
    assert not report.first_person


def test_us_the_country_is_not_a_first_person_pronoun():
    report = fact_gate.check(
        ["US drivers are paying more at the pump."], "Gas", "- US drivers are paying more", "gas"
    )
    assert not report.first_person


def test_first_person_correction_prompt_explains_the_rule():
    report = fact_gate.check(["We tested five stores."], "T", "- a reporter tested five stores", "")
    assert "never shops, tests, visits, or compares anything itself" in report.correction_prompt()


def test_non_english_is_skipped_rather_than_guessed():
    report = fact_gate.check("कीमतें बढ़ गईं", "शीर्षक", "", "", lang="hi")
    assert report.ok and not report.checked


def test_correction_prompt_names_what_was_invented():
    report = fact_gate.check("Avis added a $10 fee.", "T", RENTAL_FACTS, "")
    prompt = report.correction_prompt()
    assert "Avis" in prompt and "10" in prompt


# --- grounding quality ----------------------------------------------------- #


def test_thin_offtopic_grounding_is_rejected():
    """The three rental headlines are 'research' in name only."""
    headlines = [h.strip("- ").strip() for h in RENTAL_FACTS.strip().splitlines()]
    assert not fact_gate.enough_grounding(
        headlines, "Rental car fees that quietly inflate your final bill"
    )


def test_dense_ontopic_grounding_is_accepted():
    headlines = [h.strip("- ").strip() for h in GAS_FACTS.strip().splitlines()]
    assert fact_gate.enough_grounding(
        headlines, "Why gas prices are staying high for US drivers this fall"
    )


def test_shrinkflation_grounding_is_accepted():
    headlines = [h.strip("- ").strip() for h in SHRINKFLATION_FACTS.strip().splitlines()]
    assert fact_gate.enough_grounding(
        headlines, "What Does Shrinkflation Mean for Your Grocery Bill?"
    )


def test_no_headlines_is_rejected():
    assert not fact_gate.enough_grounding([], "anything at all")
