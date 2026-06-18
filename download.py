"""Step 9 — download a YouTube video to video.mp4.

Usage:
    python download.py "https://www.youtube.com/watch?v=..."
    python download.py            # will prompt for the URL
"""

import sys

from yt_dlp import YoutubeDL

url = sys.argv[1] if len(sys.argv) > 1 else input("YouTube URL: ").strip()

opts = {
    # Prefer an mp4 video + m4a audio and merge to mp4; fall back to best mp4/any.
    "format": "bv*[ext=mp4]+ba[ext=m4a]/b[ext=mp4]/b",
    "merge_output_format": "mp4",
    "outtmpl": "video.%(ext)s",
}

with YoutubeDL(opts) as ydl:
    ydl.download([url])

print("Saved -> video.mp4")
