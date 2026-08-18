#!/usr/bin/env python3
"""Upload a generated Short to YouTube (Data API v3).

One-time setup (see PUBLISHING.md):
  1. Google Cloud project -> enable "YouTube Data API v3".
  2. Create an OAuth client ID (type: Desktop app) -> download as client_secret.json (repo root).
  3. Add your Google account as a Test User on the OAuth consent screen.
  4. ./venv/bin/python publish_youtube.py auth   # opens a browser, authorize your channel

Then:
  ./venv/bin/python publish_youtube.py upload output/short-XXXXXXXX --privacy private

Notes:
  - Unaudited API projects can only publish as `private` (or unlisted). Flip to public in YouTube
    Studio, or request an API audit, to post publicly automatically.
  - Tokens/secrets (client_secret.json, .youtube_token.json) are gitignored.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import net_utils

# Prefer IPv4 before any Google API call — a dead IPv6 route otherwise hangs uploads for minutes.
net_utils.prefer_ipv4()

REPO = Path(__file__).resolve().parent
CLIENT_SECRET = REPO / "client_secret.json"
TOKEN = REPO / ".youtube_token.json"
SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]


def get_credentials():
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow

    creds = None
    if TOKEN.exists():
        creds = Credentials.from_authorized_user_file(str(TOKEN), SCOPES)
    if creds and creds.valid:
        return creds
    if creds and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
            TOKEN.write_text(creds.to_json(), encoding="utf-8")
            return creds
        except Exception:  # noqa: BLE001
            # Refresh token revoked/expired (Google's 7-day Testing-mode limit) — discard it and
            # fall through to a fresh browser sign-in instead of crashing.
            creds = None
    if not CLIENT_SECRET.exists():
        sys.exit(f"Missing {CLIENT_SECRET.name}. See PUBLISHING.md to create OAuth credentials.")
    flow = InstalledAppFlow.from_client_secrets_file(str(CLIENT_SECRET), SCOPES)
    creds = flow.run_local_server(port=0)
    TOKEN.write_text(creds.to_json(), encoding="utf-8")
    return creds


def load_saved_credentials():
    """Return valid Credentials from the saved token, refreshing if needed.

    Never opens a browser — returns None when no usable token exists. This is the
    non-interactive path used by the `status` / `upload-file` subcommands (which the
    web UI drives), where a blocking OAuth browser flow is not possible.
    """
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    if not TOKEN.exists():
        return None
    creds = Credentials.from_authorized_user_file(str(TOKEN), SCOPES)
    if creds and creds.valid:
        return creds
    if creds and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
            TOKEN.write_text(creds.to_json(), encoding="utf-8")
            return creds
        except Exception:
            return None
    return None


def _token_state() -> str:
    """Non-interactive auth state for the web UI's status check:

    'ok'      — a usable token exists (refreshed if it was merely expired),
    'expired' — a token exists but its refresh token is dead (re-run `auth`),
    'none'    — never authorized on this machine.

    Distinguishing 'expired' from 'none' lets the UI say "session expired, re-authorize"
    instead of a generic "set up first" — the common case, since Google revokes refresh
    tokens after 7 days while the OAuth app is in "Testing" mode.
    """
    if not TOKEN.exists():
        return "none"
    return "ok" if load_saved_credentials() is not None else "expired"


def read_meta(jobdir: Path) -> tuple[str, str, list[str]]:
    """Parse caption.txt (title / description / hashtags) written by make_short.py."""
    title, desc, tags = jobdir.name, "", []
    cap = jobdir / "caption.txt"
    if cap.exists():
        blocks = [b.strip() for b in cap.read_text(encoding="utf-8").split("\n\n") if b.strip()]
        if blocks:
            title = blocks[0]
        for b in blocks[1:]:
            if b.lstrip().startswith("#"):
                tags = [t.lstrip("#") for t in b.split() if t.strip()]
            else:
                desc = b
    return title, desc, tags


def find_video(jobdir: Path) -> Path:
    for name in ("short.mp4", "clip-1.mp4"):
        if (jobdir / name).exists():
            return jobdir / name
    vids = sorted(jobdir.glob("*.mp4"))
    if not vids:
        sys.exit(f"No .mp4 found in {jobdir}")
    return vids[0]


def _set_thumbnail(youtube, video_id: str, path: Path) -> str:
    """Set a custom thumbnail on an uploaded video.

    Custom thumbnails require a phone-verified channel, so this is best-effort: returns
    'set' on success, 'unverified' when the channel isn't eligible, else 'failed'. The
    video upload itself is never affected.
    """
    from googleapiclient.http import MediaFileUpload

    if not path.exists():
        return "failed"
    try:
        media = MediaFileUpload(str(path), mimetype="image/jpeg")
        youtube.thumbnails().set(videoId=video_id, media_body=media).execute()
        return "set"
    except Exception as e:  # noqa: BLE001 — thumbnail is optional; classify and move on
        msg = str(e).lower()
        if "unverified" in msg or "forbidden" in msg or "403" in msg:
            return "unverified"
        return "failed"


def upload(
    video: Path,
    title: str,
    description: str,
    tags: list[str],
    privacy: str,
    creds=None,
    thumbnail: Path | None = None,
) -> tuple[str, str | None]:
    """Upload the video and (optionally) set a custom thumbnail.

    Returns (video_id, thumbnail_status) where thumbnail_status is None when no thumbnail was
    provided, else 'set' / 'unverified' / 'failed'.
    """
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload

    youtube = build("youtube", "v3", credentials=creds or get_credentials())
    tag_line = " ".join(f"#{t}" for t in tags)
    shorts = "" if any(t.lower() == "shorts" for t in tags) else " #Shorts"
    full_desc = (description + "\n\n" + tag_line + shorts).strip()
    body = {
        "snippet": {
            "title": title[:100],
            "description": full_desc[:4900],
            "tags": tags[:15],
            "categoryId": "22",
        },
        "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": False},
    }
    media = MediaFileUpload(str(video), chunksize=-1, resumable=True, mimetype="video/mp4")
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)
    # num_retries adds exponential-backoff retries on transient network/5xx errors, so a brief
    # blip mid-upload self-heals instead of aborting the whole Short.
    response = request.execute(num_retries=3)
    vid = response["id"]
    thumb_status = _set_thumbnail(youtube, vid, thumbnail) if thumbnail else None
    return vid, thumb_status


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("auth", help="authorize your YouTube channel (one-time)")
    sub.add_parser("status", help="print JSON {authorized: bool} (non-interactive)")
    up = sub.add_parser("upload", help="upload a job dir's video")
    up.add_argument("jobdir")
    up.add_argument("--privacy", default="private", choices=["private", "unlisted", "public"])
    up.add_argument("--title", default="")
    # Machine-driven upload (used by the web UI): explicit file + metadata, JSON result.
    uf = sub.add_parser("upload-file", help="upload one file with explicit metadata (JSON out)")
    uf.add_argument("--video", required=True)
    uf.add_argument("--title", default="")
    uf.add_argument("--description", default="")
    uf.add_argument("--hashtags", default="", help="comma-separated tags")
    uf.add_argument("--thumbnail", default="", help="path to a JPG thumbnail (optional)")
    uf.add_argument("--privacy", default="private", choices=["private", "unlisted", "public"])
    args = ap.parse_args()

    if args.cmd == "auth":
        get_credentials()
        print("Authorized. Token saved to .youtube_token.json")
        return

    if args.cmd == "status":
        state = _token_state()
        out = {"authorized": state == "ok"}
        if state != "ok":
            out["reason"] = state  # "expired" (re-auth needed) | "none" (never authorized)
        print(json.dumps(out))
        return

    if args.cmd == "upload-file":
        creds = load_saved_credentials()
        if creds is None:
            print(json.dumps({"ok": False, "error": "not_authorized"}))
            return
        video = Path(args.video)
        if not video.exists():
            print(json.dumps({"ok": False, "error": f"file not found: {video}"}))
            return
        tags = [t.strip().lstrip("#") for t in args.hashtags.split(",") if t.strip()]
        thumb = Path(args.thumbnail) if args.thumbnail else None
        try:
            vid, thumb_status = upload(
                video, args.title or video.stem, args.description, tags, args.privacy,
                creds=creds, thumbnail=thumb,
            )
            print(json.dumps(
                {"ok": True, "videoId": vid, "url": f"https://youtu.be/{vid}", "thumbnail": thumb_status}
            ))
        except Exception as e:  # surface API errors to the caller as JSON, not a stack trace
            print(json.dumps({"ok": False, "error": str(e)}))
        return

    jobdir = Path(args.jobdir)
    if not jobdir.exists():
        sys.exit(f"Job dir not found: {jobdir}")
    video = find_video(jobdir)
    title, desc, tags = read_meta(jobdir)
    if args.title:
        title = args.title
    thumb = jobdir / "thumb.jpg"
    print(f"Uploading {video} as '{title}' ({args.privacy}) …")
    vid, thumb_status = upload(
        video, title, desc, tags, args.privacy, thumbnail=thumb if thumb.exists() else None
    )
    extra = f", thumbnail: {thumb_status}" if thumb_status else ""
    print(f"Done: https://youtu.be/{vid}  (privacy: {args.privacy}{extra})")


if __name__ == "__main__":
    main()
