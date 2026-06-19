#!/usr/bin/env python3
"""Post a generated Short to X.com (Twitter) with video.

One-time setup (see PUBLISHING.md):
  1. Create a free X Developer account + Project/App at https://developer.x.com/
  2. Set User authentication to OAuth 1.0a with Read+Write.
  3. Put these in .env:
       X_API_KEY=...        X_API_SECRET=...
       X_ACCESS_TOKEN=...   X_ACCESS_SECRET=...

Usage:
  ./venv/bin/python publish_x.py output/short-XXXXXXXX
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent


def _load_env() -> None:
    for name in (".env", ".env.example"):
        f = REPO / name
        if not f.exists():
            continue
        for line in f.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


_load_env()


def tweet_text(jobdir: Path, limit: int = 270) -> str:
    """Build tweet text from caption.txt: title + as many hashtags as fit in the limit."""
    cap = jobdir / "caption.txt"
    if not cap.exists():
        return jobdir.name
    blocks = [b.strip() for b in cap.read_text(encoding="utf-8").split("\n\n") if b.strip()]
    title = blocks[0] if blocks else jobdir.name
    tags = ""
    for b in blocks[1:]:
        if b.lstrip().startswith("#"):
            tags = b
    text = title
    for tag in tags.split():
        if len(text) + len(tag) + 1 <= limit:
            text += " " + tag
    return text[:limit]


def find_video(jobdir: Path) -> Path:
    for name in ("short.mp4", "clip-1.mp4"):
        if (jobdir / name).exists():
            return jobdir / name
    vids = sorted(jobdir.glob("*.mp4"))
    if not vids:
        sys.exit(f"No .mp4 found in {jobdir}")
    return vids[0]


def post(jobdir: Path) -> None:
    import tweepy

    keys = {k: os.environ.get(k, "") for k in ("X_API_KEY", "X_API_SECRET", "X_ACCESS_TOKEN", "X_ACCESS_SECRET")}
    missing = [k for k, v in keys.items() if not v]
    if missing:
        sys.exit(f"Missing X credentials in .env: {', '.join(missing)} (see PUBLISHING.md)")

    video = find_video(jobdir)
    text = tweet_text(jobdir)

    # Media upload uses API v1.1 (chunked video); tweet creation uses API v2.
    auth = tweepy.OAuth1UserHandler(
        keys["X_API_KEY"], keys["X_API_SECRET"], keys["X_ACCESS_TOKEN"], keys["X_ACCESS_SECRET"]
    )
    api = tweepy.API(auth)
    client = tweepy.Client(
        consumer_key=keys["X_API_KEY"],
        consumer_secret=keys["X_API_SECRET"],
        access_token=keys["X_ACCESS_TOKEN"],
        access_token_secret=keys["X_ACCESS_SECRET"],
    )

    print(f"Uploading {video} to X …")
    media = api.media_upload(filename=str(video), media_category="tweet_video", chunked=True)
    resp = client.create_tweet(text=text, media_ids=[media.media_id])
    tid = resp.data["id"]
    print(f"Posted: https://x.com/i/web/status/{tid}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("jobdir")
    args = ap.parse_args()
    jobdir = Path(args.jobdir)
    if not jobdir.exists():
        sys.exit(f"Job dir not found: {jobdir}")
    post(jobdir)


if __name__ == "__main__":
    main()
