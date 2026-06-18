"""Command-line entrypoint: `python -m src.cli <youtube-url>`."""

from __future__ import annotations

import argparse
import sys

from . import pipeline


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Create YouTube Shorts from a video URL.")
    parser.add_argument("url", help="YouTube video URL")
    parser.add_argument("--max-clips", type=int, default=5, help="Max clips to produce")
    args = parser.parse_args(argv)

    clips = pipeline.run(args.url, max_clips=args.max_clips)
    for path in clips:
        print(path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
