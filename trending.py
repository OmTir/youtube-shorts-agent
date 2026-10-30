#!/usr/bin/env python3
"""Source a trending, U.S.-relevant short-video topic from free public feeds.

Front-end of the automation funnel:

    Google Trends RSS (trending searches) + Google News RSS (top U.S. headlines)
        -> a local LLM filters/ranks for U.S. relevance + short-video suitability
        -> ONE clean topic phrase, fed into make_short.write_script()

No API keys, no paid services — stdlib ``urllib`` + ``xml`` only. Degrades gracefully: if the
feeds are unreachable or the LLM is down it falls back to an LLM niche pick, then a static
topic, so the Create pipeline never blocks.

CLI:
    python trending.py                      # print the chosen topic
    python trending.py --niche "AI"         # bias toward a niche
    python trending.py --list               # show the raw candidates it considered
"""

from __future__ import annotations

import argparse
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

import brand
import net_utils

# Prefer IPv4 before hitting Google Trends/News RSS — a dead IPv6 route otherwise stalls the
# feed fetches for minutes (they degrade to fallbacks, but slowly). Safe on IPv6-only hosts.
net_utils.prefer_ipv4()

_UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko)"
TRENDS_RSS = "https://trends.google.com/trending/rss?geo={geo}"
NEWS_RSS = "https://news.google.com/rss?hl=en-{geo}&gl={geo}&ceid={geo}:en"
NEWS_SEARCH_RSS = "https://news.google.com/rss/search?q={q}&hl=en-{geo}&gl={geo}&ceid={geo}:en"


def _fetch(url: str, timeout: int = 20) -> str:
    """GET a feed; return its body (empty string on any failure — never raises)."""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": _UA})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read().decode("utf-8", "replace")
    except Exception:  # noqa: BLE001
        return ""


def _item_titles(xml_text: str) -> list[str]:
    """Return the <title> of every <item> in an RSS document (channel title excluded)."""
    if not xml_text.strip():
        return []
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return []
    titles: list[str] = []
    for item in root.iter("item"):
        t = item.findtext("title")
        if t and t.strip():
            titles.append(t.strip())
    return titles


def fetch_trends(geo: str = "US", limit: int = 15) -> list[str]:
    """Trending search terms from Google Trends RSS (most-searched first)."""
    return _item_titles(_fetch(TRENDS_RSS.format(geo=geo)))[:limit]


def _clean_headline(title: str) -> str:
    """Drop the trailing ' - Publisher' that Google News appends to every headline."""
    return re.sub(r"\s+-\s+[^-]+$", "", title).strip()


def fetch_news(geo: str = "US", limit: int = 20) -> list[str]:
    """Top headlines from Google News RSS, with the trailing ' - Source' stripped."""
    return [_clean_headline(t) for t in _item_titles(_fetch(NEWS_RSS.format(geo=geo)))[:limit]]


def fetch_news_for(query: str, geo: str = "US", limit: int = 8) -> list[str]:
    """Current headlines ABOUT a specific topic (Google News search RSS) — used to ground the
    script in real, up-to-date facts instead of the LLM's stale training memory. Best-effort:
    returns [] on any failure so scripting still proceeds."""
    if not query.strip():
        return []
    xml = _fetch(NEWS_SEARCH_RSS.format(q=urllib.parse.quote(query), geo=geo))
    return [_clean_headline(t) for t in _item_titles(xml)[:limit]]


def fetch_niche_news(geo: str = "US", per_query: int = 4) -> list[str]:
    """Headlines that are ALREADY inside the channel's vertical (`brand.TOPIC_QUERIES`).

    The general top-headlines feed is whatever the day serves up, so relying on the LLM alone to
    filter it wastes most of the candidate pool. Searching the niche directly means the pool starts
    on-topic and the LLM only has to rank. Best-effort: unreachable queries contribute nothing.
    """
    seen: set[str] = set()
    out: list[str] = []
    for query in brand.TOPIC_QUERIES:
        for headline in fetch_news_for(query, geo=geo, limit=per_query):
            key = headline.lower()
            if key not in seen:
                seen.add(key)
                out.append(headline)
    return out


_TOPICS_SCHEMA = {
    "type": "object",
    "properties": {"topics": {"type": "array", "items": {"type": "string"}}},
    "required": ["topics"],
}

_TOPICS_PROMPT = """You pick {n} DISTINCT topics for 30-45 second vertical short-form videos for a U.S. audience.

THIS CHANNEL COVERS ONE SUBJECT ONLY: {core}.
In scope: {include}.
REJECT anything outside that subject, including: {exclude}.
A headline only qualifies if it is about what ordinary Americans pay for everyday things. If a
headline is off-subject, DISCARD it — do not stretch it to fit. Better to return fewer topics than
to return an off-subject one.
{niche}
From the headlines and searches below, choose the {n} BEST in-scope topics that are:
- currently relevant to people in the United States,
- suitable for a short, engaging, INFORMATIVE video (an explainer, tip, or "what this costs you"),
- NOT graphic, tragic, or violent.

EVERY topic MUST name a real consumer BRAND or STORE — McDonald's, Burger King, Costco, Trader
Joe's, Aldi, Starbucks, Taco Bell, Wendy's, Kroger, Toblerone, Little Debbie, and so on. This is
not a preference, it is a requirement: topics that name a brand consistently out-draw brand-free
ones ("shrinkflation", "rent versus owning", "beef prices") for the same audience in the same weeks.
A topic without a brand name in it is not a usable topic. If a headline is about an abstract trend,
find the brand inside it and build the topic on that instead, or pick a different headline.
Prefer a SPECIFIC THING the viewer could picture — a menu item, a package, a toy, a price tag —
over a general statement about the brand.

Rewrite each as a clear, specific topic phrase (max 12 words) — a topic, NOT a headline
(e.g. headline "Costco raises membership fee to 70 dollars" -> topic "What Costco's higher
membership fee costs the average shopper").
Make the {n} topics clearly distinct from each other.

On-subject headlines (PREFER THESE):
{niche_news}

Other trending searches (use ONLY if clearly in scope):
{trends}

Other headlines (use ONLY if clearly in scope):
{news}

Return JSON only: {{"topics": ["...", "..."]}}
"""


def pick_trending_topics(niche: str = "", lang: str = "en", geo: str = "US", n: int = 3) -> list[str]:
    """Source candidates from the feeds and let the local LLM propose `n` on-niche topics.

    Every topic stays inside the channel's vertical (`brand.CHANNEL_NICHE`) — that is what lets
    YouTube build a stable topic profile for the channel and expand distribution. `niche` narrows
    further WITHIN that vertical; it never widens beyond it.

    Fallback chain (never raises): LLM picks -> on-subject headlines -> general headlines/trends ->
    `brand.NICHE_FALLBACK_TOPICS`. Returns 1..n distinct topics.
    """
    niche_news = fetch_niche_news(geo)
    trends = fetch_trends(geo)
    news = fetch_news(geo)
    topics: list[str] = []

    if niche_news or trends or news:
        try:
            import make_short  # lazy: avoids a circular import (make_short imports trending)

            niche_line = (
                f'Within that subject, prefer topics about "{niche}" when good ones exist.\n'
                if niche.strip()
                else ""
            )
            out = make_short._ollama_generate(
                _TOPICS_PROMPT.format(
                    n=n,
                    core=brand.CHANNEL_NICHE,
                    include=brand.TOPIC_INCLUDE,
                    exclude=brand.TOPIC_EXCLUDE,
                    niche=niche_line,
                    niche_news="\n".join(f"- {h}" for h in niche_news) or "(none)",
                    trends="\n".join(f"- {t}" for t in trends) or "(none)",
                    news="\n".join(f"- {h}" for h in news) or "(none)",
                ),
                _TOPICS_SCHEMA,
                temperature=0.5,
            )
            topics = [str(t).strip() for t in (out or {}).get("topics") or [] if str(t).strip()]
        except Exception:  # noqa: BLE001
            pass
        if not topics:  # LLM unavailable — prefer the candidates already inside the vertical
            topics = (niche_news or news or trends)[:n]

    if not topics:  # feeds unreachable AND no LLM — stay on-niche rather than going generic.
        topics = list(brand.NICHE_FALLBACK_TOPICS[:n])

    # De-duplicate (case-insensitive), cap length, and limit to n.
    seen: set[str] = set()
    uniq: list[str] = []
    for t in topics:
        key = t.lower()
        if key not in seen:
            seen.add(key)
            uniq.append(t[:120])
    return uniq[:n]


def pick_trending_topic(niche: str = "", lang: str = "en", geo: str = "US") -> str:
    """Single best trending topic (used by `make_short.py --trending`)."""
    topics = pick_trending_topics(niche, lang, geo, n=1)
    return topics[0] if topics else brand.NICHE_FALLBACK_TOPICS[0]


def main() -> None:
    import json

    ap = argparse.ArgumentParser(description="Pick a trending U.S. short-video topic.")
    ap.add_argument("--niche", default="", help="optional niche to bias the pick")
    ap.add_argument("--geo", default="US")
    ap.add_argument("--list", action="store_true", help="print the raw candidates, then the pick")
    ap.add_argument("--suggest", type=int, default=0, metavar="N",
                    help="print N topic options as JSON {\"topics\": [...]} (used by the web UI)")
    args = ap.parse_args()

    if args.suggest:
        print(json.dumps({"topics": pick_trending_topics(args.niche, geo=args.geo, n=args.suggest)}))
        return

    if args.list:
        print(f"NICHE: {brand.CHANNEL_NICHE}")
        print("ON-SUBJECT HEADLINES:")
        for h in fetch_niche_news(args.geo):
            print("  -", h)
        print("TRENDS:")
        for t in fetch_trends(args.geo):
            print("  -", t)
        print("NEWS:")
        for h in fetch_news(args.geo):
            print("  -", h)
        print()
    print(pick_trending_topic(args.niche, geo=args.geo))


if __name__ == "__main__":
    main()
