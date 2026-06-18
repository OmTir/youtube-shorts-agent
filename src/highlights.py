"""Stage 3 — select the most clip-worthy segments from the transcript.

Selection strategy is an open decision (LLM vs heuristic; see docs/ARCHITECTURE.md).
"""

from __future__ import annotations

from .models import Segment, Word


def select_highlights(words: list[Word], max_clips: int = 5) -> list[Segment]:
    """Pick up to `max_clips` highlight segments from the transcript."""
    raise NotImplementedError("select_highlights() — pending implementation")
