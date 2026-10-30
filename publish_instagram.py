#!/usr/bin/env python3
"""Publish a Short to Instagram as a Reel via the Instagram Graph API.

Unlike YouTube (which takes a direct file upload), Instagram's API fetches the video from a
**public HTTPS URL** — so the clip must be reachable from the internet (e.g. expose the local
web app with a tunnel and set PUBLIC_BASE_URL). See PUBLISHING.md for the one-time setup.

Required env (in repo-root .env):
    IG_USER_ID        Instagram *Business/Creator* account id (linked to a Facebook Page)
    IG_ACCESS_TOKEN   long-lived access token with instagram_content_publish permission
    (PUBLIC_BASE_URL  is used by the web route to build the public --video-url)

CLI (mirrors publish_youtube.py's machine contract; prints one JSON line):
    python publish_instagram.py status
        -> {"authorized": bool, "reason"?: str}
    python publish_instagram.py upload-file --video-url <public_url> --title .. --description .. --hashtags a,b
        -> {"ok": true, "url": "<permalink>"} | {"ok": false, "error": ".."}
"""

from __future__ import annotations

import argparse
import json
import os
import time
import urllib.parse
import urllib.request
from pathlib import Path

GRAPH = "https://graph.facebook.com/v21.0"


def _load_env() -> None:
    """Minimal .env loader (no dependency), matching make_short's convention."""
    root = Path(__file__).resolve().parent
    for name in (".env", ".env.example"):
        f = root / name
        if not f.exists():
            continue
        for line in f.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            os.environ.setdefault(key.strip(), val.strip())


_load_env()

IG_USER_ID = os.environ.get("IG_USER_ID", "").strip()
IG_ACCESS_TOKEN = os.environ.get("IG_ACCESS_TOKEN", "").strip()


def _get(path: str, params: dict) -> dict:
    url = f"{GRAPH}/{path}?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(url, timeout=60) as resp:
        return json.loads(resp.read())


def _post(path: str, params: dict) -> dict:
    data = urllib.parse.urlencode(params).encode()
    req = urllib.request.Request(f"{GRAPH}/{path}", data=data)
    with urllib.request.urlopen(req, timeout=120) as resp:
        return json.loads(resp.read())


def _err_text(exc: Exception) -> str:
    """Pull Graph API's human error message out of an HTTPError body when present."""
    body = getattr(exc, "read", lambda: b"")()
    try:
        msg = json.loads(body).get("error", {}).get("message")
        if msg:
            return msg
    except Exception:  # noqa: BLE001
        pass
    return str(exc)


def configured() -> tuple[bool, str]:
    if not IG_USER_ID or not IG_ACCESS_TOKEN:
        return False, "not_configured"
    # Cheap token/account validity check.
    try:
        me = _get(IG_USER_ID, {"fields": "username", "access_token": IG_ACCESS_TOKEN})
    except Exception as exc:  # noqa: BLE001
        return False, _err_text(exc)
    return (
        (True, str(me.get("username") or ""))
        if me.get("id") or me.get("username")
        else (False, "invalid_token")
    )


def _caption(title: str, description: str, hashtags: list[str]) -> str:
    tags = " ".join(f"#{t.lstrip('#')}" for t in hashtags if t.strip())
    parts = [p for p in (title.strip(), description.strip(), tags.strip()) if p]
    return "\n\n".join(parts)[:2200]  # Instagram caption hard limit


def publish_reel(video_url: str, caption: str, poll_timeout: int = 300) -> str:
    """Container → poll until processed → publish. Returns the Reel's permalink URL."""
    container = _post(
        f"{IG_USER_ID}/media",
        {
            "media_type": "REELS",
            "video_url": video_url,
            "caption": caption,
            "access_token": IG_ACCESS_TOKEN,
        },
    )
    creation_id = container.get("id")
    if not creation_id:
        raise RuntimeError(f"no container id in response: {container}")

    # Instagram transcodes the fetched video asynchronously; wait for FINISHED.
    deadline = poll_timeout
    while deadline > 0:
        st = _get(
            creation_id,
            {"fields": "status_code,status", "access_token": IG_ACCESS_TOKEN},
        )
        code = st.get("status_code")
        if code == "FINISHED":
            break
        if code in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"media processing {code}: {st.get('status')}")
        time.sleep(5)
        deadline -= 5
    else:
        raise RuntimeError("timed out waiting for Instagram to process the video")

    published = _post(
        f"{IG_USER_ID}/media_publish",
        {"creation_id": creation_id, "access_token": IG_ACCESS_TOKEN},
    )
    media_id = published.get("id")
    if not media_id:
        raise RuntimeError(f"publish failed: {published}")
    try:
        link = _get(media_id, {"fields": "permalink", "access_token": IG_ACCESS_TOKEN})
        return str(
            link.get("permalink") or f"https://www.instagram.com/reel/{media_id}/"
        )
    except Exception:  # noqa: BLE001
        return f"https://www.instagram.com/p/{media_id}/"


def main() -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status", help="print JSON {authorized: bool} (non-interactive)")
    uf = sub.add_parser(
        "upload-file", help="publish one Reel from a public video URL (JSON out)"
    )
    uf.add_argument("--video-url", required=True, help="PUBLIC https URL to the mp4")
    uf.add_argument("--title", default="")
    uf.add_argument("--description", default="")
    uf.add_argument("--hashtags", default="", help="comma-separated tags")
    # Accepted for a uniform contract with publish_youtube.py; Instagram has no per-post privacy.
    uf.add_argument("--privacy", default="public")
    args = ap.parse_args()

    if args.cmd == "status":
        ok, reason = configured()
        out = {"authorized": ok}
        if not ok:
            out["reason"] = reason
        print(json.dumps(out))
        return

    if args.cmd == "upload-file":
        ok, reason = configured()
        if not ok:
            print(json.dumps({"ok": False, "error": "not_authorized"}))
            return
        hashtags = [t.strip() for t in args.hashtags.split(",") if t.strip()]
        caption = _caption(args.title, args.description, hashtags)
        try:
            url = publish_reel(args.video_url, caption)
            print(json.dumps({"ok": True, "url": url}))
        except Exception as exc:  # noqa: BLE001
            print(json.dumps({"ok": False, "error": _err_text(exc)}))
        return


if __name__ == "__main__":
    main()
