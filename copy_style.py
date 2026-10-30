"""Shared copywriting guidance for titles, descriptions, and hashtags.

One source of truth so every pipeline (clip / create / script / animated) writes listings the same
way — American-creator-style clickable titles, keyword-rich descriptions, and a few searchable
hashtags. These strings are injected into the LLM prompts; keep them free of `{}` so they stay safe
to pass through `str.format(...)` templates.
"""

from __future__ import annotations

import re

# Titles that read like a top U.S. short-form creator wrote them: curiosity-driven, specific, and
# clickable — but truthful. Examples are English (the primary/default voice); non-Latin languages
# still get the patterns, and the native-script cleanup downstream strips any English that leaks in.
TITLE_GUIDANCE = (
    "Write the title like a top U.S. short-form creator: curiosity-driven and clickable, but "
    "CLEAR over clever and always truthful — never invent facts, and NEVER use confusing metaphors "
    "or wordplay (a viewer must grasp the topic in one glance). VARY the first word — do NOT start "
    "every title with 'How'; rotate among 'Why', a number, a question, 'vs', or a bold claim. "
    "PUT THE VIEWER'S OWN THING AT STAKE. The strongest titles name something the viewer already "
    "buys or likes and then threaten or overturn it — it is worse than they think, it is going "
    "away, it lost to a rival. Prefer \"Your\"/\"You\" phrasing. Stake-framed titles consistently "
    "out-draw neutral announcements. Do NOT write a title that merely announces something exists "
    "or has launched. "
    "BANNED in titles, exactly as in the spoken hook: \"You Won't Believe\", \"Did You Know\", "
    "\"The Answer Might Surprise You\", \"This Is Why\", \"Wait Until You See\". They read as "
    "clickbait, they promise what the script cannot pay off, and they waste the words a viewer "
    "scans in one glance. "
    "The title MUST describe what THIS script actually says. If the script does not compare two "
    "things, do not write a 'vs' title. If the script names no number, do not put a number in the "
    "title. A title promising something the script never delivers loses the viewer immediately. "
    "The shapes below are PATTERNS, not text to copy — never reuse their wording or their "
    "subjects, and fill them with this script's own subject: "
    '"BRAND vs BRAND: Who Really Wins?"; "BRAND Just CHANGED THING"; "Why BRAND Is DOING THING"; '
    "or a number/time hook. 5-9 words, Title Case, no quotes, no emojis. "
    "Avoid dry encyclopedic titles AND obscure phrasing."
)

# Keyword-rich, search-friendly descriptions (2-3 sentences). Hashtags are added separately, so the
# model must NOT put them here.
DESCRIPTION_GUIDANCE = (
    "Write a keyword-rich description of 2-3 sentences that naturally works in the main topic and "
    "related search terms, and tells the viewer what they will learn. "
    'Example style: "Discover how Napoleon Bonaparte changed Europe forever in just 60 seconds. '
    "Learn about his rise to power, greatest victories, and ultimate downfall in this quick history "
    'short." Do NOT include hashtags or emojis in the description.'
)

# A few relevant, searchable tags — quality over quantity.
HASHTAG_GUIDANCE = (
    "Give 4-6 short, searchable, relevant hashtags in Title Case (e.g. History, WorldHistory, "
    "Napoleon, Finance, USA, Economics, Business), no '#' and no spaces inside a tag. Pick tags a "
    "real viewer would search; do not overuse or add irrelevant/spammy tags. #Shorts is added "
    "automatically."
)

# A punchy 2-4 word ALL-CAPS hook rendered big on the thumbnail (e.g. "NAPOLEON", "CONQUERED EUROPE").
THUMB_TEXT_GUIDANCE = (
    "Give a 2-4 word ALL-CAPS hook for the video thumbnail — the boldest, most intriguing phrase "
    'from the topic (e.g. "NAPOLEON", "CONQUERED EUROPE", "MARKET CRASH"). No punctuation, no '
    "hashtags, no quotes."
)

_STOPWORDS = {
    "the",
    "a",
    "an",
    "of",
    "to",
    "in",
    "on",
    "for",
    "and",
    "or",
    "with",
    "how",
    "why",
    "what",
    "who",
    "that",
    "this",
    "is",
    "are",
    "it",
    "at",
    "by",
    "from",
    "your",
    "you",
    "we",
    "they",
    "his",
    "her",
    "was",
    "were",
    "as",
    "into",
    "just",
    "seconds",
    "second",
}


# Combining marks for the scripts this project renders (see brand.FONTS). Python's `re` has no
# \p{M}, and marks are NOT alphanumeric, so a bare `[^\W_]+` breaks a word at every one of them
# — हनुमान would come out as "हन म न". They may never start a word, only continue one.
_MARKS = (
    "ऀ-ःऺ-ॏ॑-ॗॢ-ॣ"  # Devanagari
    "ً-ٰٟۖ-ۜ۟-ۤۧ-۪ۨ-ۭ"  # Arabic
)
_WORD_RE = re.compile(rf"[^\W_](?:[^\W_]|[{_MARKS}])*", re.UNICODE)


def thumb_text_from_title(title: str, max_words: int = 3) -> str:
    """Fallback thumbnail hook: the strongest 2-3 content words from the title, ALL CAPS.

    Used when the LLM did not supply a dedicated `thumb_text` (or in clip mode). Keeps word order so
    the phrase still reads naturally (e.g. "How Napoleon Conquered Europe" -> "NAPOLEON CONQUERED").
    """
    words = _WORD_RE.findall(title or "")
    content = [w for w in words if w.lower() not in _STOPWORDS and len(w) >= 3]
    picked = content[:max_words] if content else words[:max_words]
    text = " ".join(picked).upper().strip()
    return text or (title or "").upper().strip()[:24]
