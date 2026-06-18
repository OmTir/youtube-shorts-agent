"""Shared data structures passed between pipeline stages.

Kept deliberately small. Stages exchange these plus explicit file paths.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Word:
    """A single transcribed word with timing (seconds)."""

    text: str
    start: float
    end: float


@dataclass
class Segment:
    """A selected highlight to turn into one short clip."""

    start: float
    end: float
    title: str = ""
    words: list[Word] = field(default_factory=list)

    @property
    def duration(self) -> float:
        return self.end - self.start
