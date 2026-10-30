"""Factual gate for generated hooks and titles.

A small local model pushed to open with a concrete specific will invent one. Observed on this
pipeline: "Avis is quietly adding a $10 daily fee", "Shell is quietly raising its fuel prices",
"Costco just raised its membership fee by $60" (the real rise was $60 -> $65). None of those
companies or figures appeared in the sourced headlines. Prompt wording alone did not stop it —
four rewordings each moved the failure rather than removing it.

So this module checks the output instead of trusting the prompt. Every number and every proper
noun in the HOOK and the TITLE must appear in the grounding material (the researched headlines
plus the topic itself). Anything else is treated as invented, and `make_short.write_script`
regenerates against the specific complaint.

Deliberately heuristic and dependency-free: it over-flags rather than under-flags, because the
cost of a false flag is one extra regeneration while the cost of a miss is a false claim about a
real business published to a real audience.

English only — the entity heuristic is capitalisation-based, which does not transfer to Devanagari
or Arabic. `check()` returns a passing report for other languages rather than guessing.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field

# How many times to regenerate against the gate before giving up. The final attempt always bans
# specifics outright rather than repeating the same complaint.
ATTEMPTS = int(os.environ.get("FACT_GATE_ATTEMPTS", "3"))
# Refuse to render a script that still asserts unsourced claims. Set FACT_GATE_STRICT=0 to warn
# and render anyway — only sensible when a human reviews every clip before publishing.
STRICT = os.environ.get("FACT_GATE_STRICT", "1").lower() not in ("0", "false", "no")

# Capitalised tokens that are not checkable entities: sentence starters, function words, demonyms,
# and our own branded outro wording. A real brand name will not appear here — note that genuinely
# ambiguous brands (Target, Shell, Apple, Visa) are deliberately ABSENT, so they are treated as
# entities and must be grounded. That is the behaviour we want: "Shell" was a real fabrication.
_NON_ENTITY: frozenset[str] = frozenset(
    """
    a an and are as at be because been before but by can could did do does for from had has have
    here how if in into is it its may might more most much no not now of on one only or other our
    over should so some such than that the their then there these they this those to two three
    under until up us was we were what when where which while who why will with would you your
    yours every even still just also about after against all always any been both each few least
    less like made make many never new next often once own same see seen since take than those
    through too under very well what whatever whether yet
    america american americans nation national states united country countries
    comment subscribe daily money news wallet shorts video watch
    monday tuesday wednesday thursday friday saturday sunday
    january february march april may june july august september october november december
    """.split()
) | frozenset(re.findall(r"[a-z]+", os.environ.get("BRAND_NAME", "").lower()))  # your own channel name

# A number as written in copy: 60, $60, 7%, 7,000, $4.50, 14.5%. The currency/percent marker is
# captured because it changes what counts as support — see _number_supported.
_NUMBER_RE = re.compile(r"(\$)?(\d[\d,]*(?:\.\d+)?)(%)?")
# A capitalised word, optionally possessive: Costco, Costco's, McDonald's, US
_ENTITY_RE = re.compile(r"\b[A-Z][A-Za-z]*(?:['’]s)?\b")

# Grounding-quality thresholds. The Avis failure had 3 headlines, all off-topic; the two topics
# that produced sound scripts had 8 each, mostly on-topic.
MIN_HEADLINES = 5
MIN_RELEVANT = 3
_STEM_LEN = 5


def _norm_number(raw: str) -> str:
    """'$7,000' -> '7000', '7%' -> '7'. The bare digits are what we look for in the facts."""
    return raw.strip("$%").replace(",", "")


def number_claims(text: str) -> list[tuple[str, str]]:
    """Every numeric claim as (bare digits, marker), where marker is '$', '%' or ''.

    The marker matters: a script asserting "$63" is not supported by a stray "63" sitting in an
    unrelated headline. That exact false negative shipped a "$63 fast food taco meal" hook.
    """
    seen: set[tuple[str, str]] = set()
    out: list[tuple[str, str]] = []
    for dollar, digits, percent in _NUMBER_RE.findall(text or ""):
        value = _norm_number(digits)
        marker = dollar or percent or ""
        if value and (value, marker) not in seen:
            seen.add((value, marker))
            out.append((value, marker))
    return out


def numbers_in(text: str) -> list[str]:
    """Every numeric claim in `text`, normalised to bare digits and de-duplicated in order."""
    seen: set[str] = set()
    out: list[str] = []
    for value, _marker in number_claims(text):
        if value not in seen:
            seen.add(value)
            out.append(value)
    return out


def entities_in(text: str) -> list[str]:
    """Capitalised tokens that look like named entities (brands, products, places).

    Sentence-initial words cannot be excluded — the fabricated hooks all began with the invented
    brand ("Avis is…", "Shell is…") — so the `_NON_ENTITY` stoplist carries the load instead.
    """
    seen: set[str] = set()
    out: list[str] = []
    for raw in _ENTITY_RE.findall(text or ""):
        token = re.sub(r"['’]s$", "", raw)
        key = token.lower()
        if len(token) < 3 or key in _NON_ENTITY or key in seen:
            continue
        seen.add(key)
        out.append(token)
    return out


def _number_supported(value: str, corpus: str, marker: str = "") -> bool:
    """True if `value` appears in the corpus as a standalone number of the same KIND.

    Bounded so 7 does not match 7000 — claiming a precision the source never stated ("$4.50" from
    a source saying "above $4") is exactly the fabrication we are catching.

    A priced claim needs a priced source: "$63" is not supported by a bare "63" that happens to sit
    in an unrelated headline. Same for percentages. Bare numbers still match bare numbers.
    """
    digits = re.escape(value)
    if marker == "$":
        return re.search(rf"\$\s?{digits}(?!\d)|(?<!\d){digits}\s*(?:dollar|usd)", corpus, re.I) is not None
    if marker == "%":
        return re.search(rf"(?<!\d){digits}\s*(?:%|percent)", corpus, re.I) is not None
    return re.search(rf"(?<!\d){digits}(?!\d)", corpus) is not None


# First-person subject pronouns. This is a faceless channel that reports on sourced headlines; it
# never shops, tests, or compares anything itself. The model kept lifting reporters' first-person
# framing straight out of the headlines — "I took my list there too", "we found the cheapest store"
# — which asserts an experiment that never happened. Only subject pronouns are listed: possessives
# and object forms ("costing us money") are idiomatic and not experiential claims.
_FIRST_PERSON_RE = re.compile(r"\b(I|I'm|I've|I'd|I'll|we|we're|we've|we'd|we'll)\b", re.I)


def first_person_in(text: str) -> list[str]:
    """First-person subject pronouns, which a faceless channel must never use about itself."""
    seen: set[str] = set()
    out: list[str] = []
    for raw in _FIRST_PERSON_RE.findall(text or ""):
        key = raw.lower()
        if key not in seen:
            seen.add(key)
            out.append(raw)
    return out


@dataclass
class FactReport:
    """What the gate found. `ok` means the hook and title assert nothing the sources do not."""

    unsupported_numbers: list[str] = field(default_factory=list)
    unsupported_entities: list[str] = field(default_factory=list)
    first_person: list[str] = field(default_factory=list)
    checked: bool = True

    @property
    def ok(self) -> bool:
        return not (self.unsupported_numbers or self.unsupported_entities or self.first_person)

    def summary(self) -> str:
        parts = []
        if self.unsupported_entities:
            parts.append("names not in the sources: " + ", ".join(self.unsupported_entities))
        if self.unsupported_numbers:
            parts.append("figures not in the sources: " + ", ".join(self.unsupported_numbers))
        if self.first_person:
            parts.append("first-person claims: " + ", ".join(self.first_person))
        return "; ".join(parts)

    def correction_prompt(self) -> str:
        """A specific complaint to regenerate against, naming what was invented."""
        lines = ["Your previous draft asserted things the supplied facts do not support."]
        if self.unsupported_entities:
            lines.append(
                "These names appear NOWHERE in the facts: "
                + ", ".join(self.unsupported_entities)
                + ". Do not name any company, product, or place unless it appears in the facts "
                "above or in the topic — describe the category instead."
            )
        if self.unsupported_numbers:
            lines.append(
                "These figures appear NOWHERE in the facts: "
                + ", ".join(self.unsupported_numbers)
                + ". Do not state any price, percentage, or figure unless it appears verbatim in "
                "the facts above."
            )
        if self.first_person:
            lines.append(
                "You wrote in the first person (" + ", ".join(self.first_person) + "). This "
                "channel never shops, tests, visits, or compares anything itself — it reports what "
                "the sources say. Never write \"I\" or \"we\". If a source reporter did the "
                "experiment, attribute it to them or state the finding impersonally."
            )
        lines.append("Rewrite the script using only what the facts actually state.")
        return " ".join(lines)


# Regenerating with "use no numbers and no names at all" is the terminal fallback: a true, plainer
# hook beats a punchy invented one.
NO_SPECIFICS_PROMPT = (
    "Your drafts keep inventing facts. Write the HOOK and TITLE with NO numbers, NO prices, NO "
    "percentages, and NO company, product, or place names at all. Describe the change in plain "
    "category terms (for example \"grocery prices\", \"fast food chains\", \"drivers\"). Every "
    "other rule still applies: at most 12 words, no wind-up opener, and end on a question."
)


def check(
    spoken: str | list[str], title: str, facts: str, topic: str = "", lang: str = "en"
) -> FactReport:
    """Flag every number and name the grounding material does not support.

    `spoken` is the whole script — every narrated line, not just the hook. Gating the hook alone
    does not work: with the hook constrained, the model simply moved the invention one line down
    ("That's a $1.50 bump from last year's summer average", from sources that never said it). A
    false figure is equally published whether it is spoken first or third.

    The topic counts as grounding: if the user asked about Costco, naming Costco is legitimate.

    Numbers are checked across the spoken lines AND the title — the worst observed failure put a
    false figure in the title ("Costco Just Raised Its Membership Fee By $60"). Entities are
    checked in the spoken lines ONLY: titles are Title Case by house style
    (`copy_style.TITLE_GUIDANCE`), so every word is capitalised and capitalisation carries no
    signal there — checking them flags ordinary verbs like "Shrunk".
    """
    if lang != "en":
        return FactReport(checked=False)

    lines = [spoken] if isinstance(spoken, str) else [str(s) for s in spoken]
    narration = " ".join(lines)
    corpus = f"{facts}\n{topic}"
    corpus_numbers = corpus.replace(",", "")
    corpus_lower = corpus.lower()

    return FactReport(
        unsupported_numbers=[
            value
            for value, marker in number_claims(f"{narration} {title}")
            if not _number_supported(value, corpus_numbers, marker)
        ],
        unsupported_entities=[
            e for e in entities_in(narration) if e.lower() not in corpus_lower
        ],
        # Spoken lines only: a first-person TITLE is usually a quoted article headline, whereas a
        # first-person narration is the channel claiming it did the thing.
        first_person=first_person_in(narration),
    )


def _content_words(text: str) -> set[str]:
    """Stemmed content words, for judging whether a headline is actually about the topic."""
    return {
        w[:_STEM_LEN]
        for w in re.findall(r"[a-z]+", (text or "").lower())
        if len(w) > 3 and w not in _NON_ENTITY
    }


def enough_grounding(headlines: list[str], topic: str) -> bool:
    """True if the researched headlines are dense and on-topic enough to ground a claim.

    The Avis fabrication came from three headlines about the Fed, credit cards, and NY car
    insurance — technically "research", actually noise. Feeding that to the model is worse than
    feeding it nothing, because the gate then has a corpus that licenses stray words.
    """
    if len(headlines) < MIN_HEADLINES:
        return False
    topic_words = _content_words(topic)
    if not topic_words:
        return False
    relevant = sum(1 for h in headlines if _content_words(h) & topic_words)
    return relevant >= MIN_RELEVANT
