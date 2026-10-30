"""Brand kit — one source of truth for how every video looks and feels.

Fonts, accent colours, pacing, the intro-hook style, and the audio-asset folders live here so
all four pipelines (clip / create / animated / full) render with the SAME thumbnail style, the same
fonts and colours, a consistent opening hook, and similar pacing. Change it here, change it
everywhere.

Every value can be overridden from the environment / repo-root .env, following the project
convention (constants read from os.environ at import, sane defaults, no secrets).
"""

from __future__ import annotations

import os
from pathlib import Path

REPO = Path(__file__).resolve().parent

# --- Fonts (per language) -------------------------------------------------- #
# System font paths. Used by both burned-in captions and thumbnails so text always matches.
# Swap these (or drop a bundled .ttf and point here) to rebrand the typography in one place.
FONTS: dict[str, list[str]] = {
    "en": [
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
    ],
    "hi": [
        "/System/Library/Fonts/Supplemental/Devanagari Sangam MN.ttc",
        "/System/Library/Fonts/Supplemental/DevanagariMT.ttc",
    ],
    "ar": [
        "/System/Library/Fonts/Supplemental/Damascus.ttc",
        "/System/Library/Fonts/Supplemental/Baghdad.ttc",
    ],
}

# --- Colours (RGBA) -------------------------------------------------------- #
# Highlighted keywords cycle through these accents (yellow, cyan) over white text with a dark
# outline — the high-contrast U.S.-creator look, identical on captions and thumbnails.
ACCENT_COLORS: list[tuple[int, int, int, int]] = [
    (255, 214, 10, 255),   # yellow
    (34, 211, 238, 255),   # cyan
]
TEXT_WHITE: tuple[int, int, int, int] = (255, 255, 255, 255)
STROKE_DARK: tuple[int, int, int, int] = (0, 0, 0, 240)

# --- Pacing (consistent across every video) -------------------------------- #
# create mode: how long each B-roll visual stays on screen before cutting.
CUT_SECONDS = float(os.environ.get("BRAND_CUT_SECONDS", "2.7"))
# animated mode: per-scene duration is derived from narration, then clamped into this range.
SCENE_MIN = float(os.environ.get("BRAND_SCENE_MIN", "2.0"))
SCENE_MAX = float(os.environ.get("BRAND_SCENE_MAX", "4.0"))
WORDS_PER_SEC = float(os.environ.get("BRAND_WPS", "2.7"))
# Ken-Burns zoom target — a touch snappier than a gentle drift.
MOTION_ZOOM = float(os.environ.get("BRAND_MOTION_ZOOM", "1.18"))

# Thumbnail baked into the START of the video (so it becomes YouTube's thumbnail WITHOUT a
# verified channel, which is required to upload a custom thumbnail via the API). Held for a brief
# beat before the hook so it doesn't eat into the first-2-seconds retention window.
POSTER_HOLD = float(os.environ.get("BRAND_POSTER_HOLD", "0.6"))  # seconds
VIDEO_W = 1080
VIDEO_H = 1920

# --- Opening hook (branding through a consistent style, not a canned line) -- #
# The single highest-leverage prompt in the repo: it owns the first 2 seconds, which is where
# Shorts retention is won or lost. Abstract guidance ("write a scroll-stopping hook") is NOT enough
# for a small local model — it defaults to a wind-up opener that burns the window before saying
# anything. So this mirrors the shape that makes copy_style.TITLE_GUIDANCE work: hard constraints,
# an explicit banlist, and worked examples. Keep it free of braces (it is injected into
# `str.format(...)` templates).
HOOK_GUIDANCE = (
    "ONE spoken sentence of at most 12 words that opens the video cold. Something concrete MUST "
    "appear in the first 4 words — a brand name, a place, or the thing that changed — so the very "
    "first word carries information rather than throat-clearing. State the most surprising "
    "concrete fact outright; do NOT tease it, do NOT announce the topic, and do NOT promise what "
    "is coming. "
    "NEVER INVENT A NUMBER: use a price, percentage, or dollar figure ONLY if it appears in the "
    "facts supplied above. With no supplied figure, open on the brand or the change itself and "
    "state no number at all — a hook with no number beats a hook with a made-up one. "
    "NEVER INVENT A NAME: name a company, product, or place ONLY if it appears in the topic or in "
    "the facts supplied above. Attributing an action to a real business that was not reported is "
    "a factual error. With no name available, describe the category instead (for example "
    "\"fast food chains\", \"grocery stores\", \"drivers in some states\"). "
    "BANNED openers — never begin with any of these: "
    '"You won\'t believe", "Did you know", "Imagine", "Here\'s the thing", "Let me tell you", '
    '"In this video", "Have you ever". '
    "The hook MUST state something the supplied facts actually say about THIS topic, in your own "
    "words. Do NOT reuse a sentence shape from these instructions — in particular never write "
    "that something is \"quietly shrinking\" unless the facts say exactly that. "
    "LEAD WITH A THING, NOT A TREND. Name a specific product, item, menu, store, or object the "
    "viewer could picture or has held — that is what stops a scroll. An abstract economic concept "
    "(inflation, shrinkflation, market conditions, household budgets) is NOT a thing; if the topic "
    "is abstract, find the concrete item inside it and open on that instead. "
    "PUT THE VIEWER'S OWN THING AT STAKE. Naming the object is not enough — say what it means FOR "
    "THEM: something they buy is worse than they think, is going away, is costing them more, or "
    "was beaten by something else. Address them as \"you\" or \"your\". Neutral announcements "
    "die: titles that put the viewer's own thing at stake (\"Your Favorite Costco Items Could "
    "Disappear\") consistently out-draw bare announcements (\"Fall Fast Food Is Here\"). "
    "Never open with a bare announcement that something exists, launched, or arrived. "
    "Pick whichever of these openings genuinely fits the facts you were given: "
    "state the change itself; state what it costs or saves the viewer; contrast then with now; "
    "or state the part that is counter-intuitive. If the facts do not support a punchy opening, "
    "write the plainest true sentence about the topic instead."
)

# --- Series badge (format recognition) ------------------------------------- #
# A faceless channel converts subscribers through FORMAT recognition, not personality: the fifth
# video has to feel like the first four. Stock-footage Shorts with captions all look alike, so
# views do not turn into subscribers.
# This is a small, persistent, always-on mark so a returning viewer recognises the channel before
# the voiceover starts. Deliberately understated: it sits above the captions and never competes
# with the hook. Off by default; set BRAND_SERIES_TEXT="YOUR CHANNEL · TOPIC" to enable it.
# BRAND_NAME is your channel's name as the script writer should refer to it (optional).
CHANNEL_NAME = os.environ.get("BRAND_NAME", "")
SERIES_BADGE_TEXT = os.environ.get("BRAND_SERIES_TEXT", "")
SERIES_BADGE_Y = int(os.environ.get("BRAND_SERIES_Y", "150"))  # above the subscribe cue at 280
SERIES_BADGE_SIZE = int(os.environ.get("BRAND_SERIES_SIZE", "34"))

# --- Subscribe cue (VISUAL, and early) ------------------------------------- #
# The spoken subscribe outro was removed: a line at ~18s cannot convert when the average Short view
# lasts only a few seconds, so the ask has to be on screen while people are still there. This
# renders a small chip early in the clip instead —
# it costs no runtime (unlike a spoken line, which lowered completion percentage).
# Set BRAND_SUBSCRIBE_TEXT="" to turn the cue off entirely.
SUBSCRIBE_CUE_TEXT = os.environ.get("BRAND_SUBSCRIBE_TEXT", "SUBSCRIBE")
SUBSCRIBE_CUE_START = float(os.environ.get("BRAND_SUBSCRIBE_START", "1.5"))
SUBSCRIBE_CUE_END = float(os.environ.get("BRAND_SUBSCRIBE_END", "5.0"))
SUBSCRIBE_CUE_Y = int(os.environ.get("BRAND_SUBSCRIBE_Y", "280"))  # top area; captions sit bottom
SUBSCRIBE_RED: tuple[int, int, int, int] = (204, 0, 0, 235)

# --- Channel topic policy (what this channel is ABOUT) --------------------- #
# YouTube builds a topic profile per channel and expands distribution into the audience that
# matches it. Scattershot topics mean it never finds one — views without subscribers. Locking the
# vertical here (and enforcing it in trending.py) is what makes the channel classifiable.
# All three are prompt fragments: keep them brace-free.
CHANNEL_NICHE = os.environ.get("BRAND_NICHE", "US retail and everyday prices")
TOPIC_INCLUDE = os.environ.get(
    "BRAND_TOPIC_INCLUDE",
    "grocery and food prices, shrinkflation, big-box and discount retailers (Walmart, Costco, "
    "Target, Amazon, Kroger, Aldi, Dollar General), fast food menus and pricing (McDonald's, "
    "Chipotle, Starbucks), gas prices, rent and housing costs, everyday fees and subscriptions, "
    "membership price changes, store closures and openings, retail layoffs, product recalls, "
    "and shopping habits of ordinary Americans",
)
TOPIC_EXCLUDE = os.environ.get(
    "BRAND_TOPIC_EXCLUDE",
    "elections and party politics, war and foreign affairs, sports scores and athletes, "
    "celebrity gossip and entertainment, crypto and stock-price moves, gadget reviews, "
    "and anything graphic, tragic, or violent",
)
# Google News search queries that pull an ALREADY on-niche candidate pool, so the vertical is
# enforced at the source rather than only by the LLM filter downstream.
TOPIC_QUERIES: list[str] = [
    "grocery prices",
    "Walmart prices",
    "Costco",
    "fast food prices",
    "gas prices",
    "rent prices",
    "shrinkflation",
    "retail store closures",
]

# Evergreen on-niche topics for the degraded path (feeds unreachable AND the LLM down). The
# pipeline must never fall back to a generic off-niche topic — that is what breaks the profile.
NICHE_FALLBACK_TOPICS: list[str] = [
    "Why your grocery bill keeps climbing at Walmart",
    "How shrinkflation quietly shrinks what you buy",
    "Costco membership fees and what they really cost you",
    "The hidden fees inflating your everyday spending",
    "Why fast food combos cost more than they used to",
]

# --- Audio assets (royalty-free, user-supplied) ---------------------------- #
# Drop tracks into music/<mood>/ and stings into sfx/. Empty folders => silent (the pipeline
# still renders). This keeps copyrighted audio out of the repo while making the wiring ready.
MUSIC_DIR = Path(os.environ.get("MUSIC_DIR", str(REPO / "music")))
SFX_DIR = Path(os.environ.get("SFX_DIR", str(REPO / "sfx")))
MUSIC_VOLUME = float(os.environ.get("MUSIC_VOLUME", "0.16"))  # bed level before ducking
SFX_VOLUME = float(os.environ.get("SFX_VOLUME", "0.8"))       # intro sting level
AUDIO_EXTS = (".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac", ".opus")
