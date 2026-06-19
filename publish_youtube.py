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
import sys
from pathlib import Path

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
        creds.refresh(Request())
        TOKEN.write_text(creds.to_json(), encoding="utf-8")
        return creds
    if not CLIENT_SECRET.exists():
        sys.exit(f"Missing {CLIENT_SECRET.name}. See PUBLISHING.md to create OAuth credentials.")
    flow = InstalledAppFlow.from_client_secrets_file(str(CLIENT_SECRET), SCOPES)
    creds = flow.run_local_server(port=0)
    TOKEN.write_text(creds.to_json(), encoding="utf-8")
    return creds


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


def upload(video: Path, title: str, description: str, tags: list[str], privacy: str) -> str:
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload

    youtube = build("youtube", "v3", credentials=get_credentials())
    full_desc = (description + "\n\n" + " ".join(f"#{t}" for t in tags) + "\n\n#Shorts").strip()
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
    response = request.execute()
    return response["id"]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("auth", help="authorize your YouTube channel (one-time)")
    up = sub.add_parser("upload", help="upload a job dir's video")
    up.add_argument("jobdir")
    up.add_argument("--privacy", default="private", choices=["private", "unlisted", "public"])
    up.add_argument("--title", default="")
    args = ap.parse_args()

    if args.cmd == "auth":
        get_credentials()
        print("Authorized. Token saved to .youtube_token.json")
        return

    jobdir = Path(args.jobdir)
    if not jobdir.exists():
        sys.exit(f"Job dir not found: {jobdir}")
    video = find_video(jobdir)
    title, desc, tags = read_meta(jobdir)
    if args.title:
        title = args.title
    print(f"Uploading {video} as '{title}' ({args.privacy}) …")
    vid = upload(video, title, desc, tags, args.privacy)
    print(f"Done: https://youtu.be/{vid}  (privacy: {args.privacy})")


if __name__ == "__main__":
    main()
