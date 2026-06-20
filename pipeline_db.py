"""Best-effort PostgreSQL recording for pipeline runs.

A Recorder mirrors the orchestrator's emitted events into the `jobs`, `job_stages`,
`clips`, `job_errors` and `job_events` tables so every run is tracked for reporting and
analysis. Recording is deliberately fault-tolerant: if the database is unavailable or any
write fails, the pipeline continues unaffected (we only log a warning to stderr).

Connection: DATABASE_URL (default postgresql:///youtube_shorts_agent).
"""

from __future__ import annotations

import json
import os
import sys
from typing import Any

DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql:///youtube_shorts_agent")
_STAGES = ("download", "transcribe", "highlights", "render")


class Recorder:
    def __init__(
        self,
        job_key: str,
        url: str,
        max_clips: int,
        source: str = "cli",
        model: str | None = None,
    ) -> None:
        self.enabled = False
        self.job_id: int | None = None
        self.current_stage: str | None = None
        self._conn = None
        try:
            import psycopg

            self._conn = psycopg.connect(DATABASE_URL, autocommit=True, connect_timeout=5)
            row = self._conn.execute(
                """
                INSERT INTO jobs (job_key, youtube_url, requested_max_clips, source, model_used,
                                  status, started_at)
                VALUES (%s, %s, %s, %s, %s, 'running', now())
                ON CONFLICT (job_key) DO UPDATE SET status = 'running', started_at = now()
                RETURNING id
                """,
                (job_key, url, max_clips, source, model),
            ).fetchone()
            self.job_id = row[0]
            self.enabled = True
        except Exception as exc:  # noqa: BLE001
            self._warn(f"recording disabled ({exc})")

    # -- public API ---------------------------------------------------------
    def set_video(self, title: str | None, source_path: str | None) -> None:
        self._exec(
            "UPDATE jobs SET video_title = %s, source_path = %s WHERE id = %s",
            (title, source_path, self.job_id),
        )

    def handle(self, ev: dict[str, Any]) -> None:
        """Mirror one emitted event into the database."""
        if not self.enabled:
            return
        t = ev.get("type")
        try:
            if t == "progress":
                self._progress(ev.get("stage"), ev.get("pct"), ev.get("label"))
            elif t == "transcript":
                self._transcript(ev)
            elif t == "clip":
                self._clip(ev)
            elif t == "done":
                self._done(int(ev.get("count", 0)))
            elif t == "error":
                self._error(ev.get("message", ""))
            elif t == "log":
                self._maybe_clip_error(ev.get("message", ""))
            if t in ("progress", "clip", "log", "done", "error"):
                self._event(ev)
        except Exception as exc:  # noqa: BLE001
            self._warn(f"event write failed ({exc})")

    def close(self) -> None:
        if self._conn is not None:
            try:
                self._conn.close()
            except Exception:  # noqa: BLE001
                pass

    # -- internals ----------------------------------------------------------
    def _progress(self, stage: str | None, pct, message) -> None:
        if stage and stage in _STAGES and stage != self.current_stage:
            if self.current_stage:
                self._exec(
                    "UPDATE job_stages SET status='succeeded', finished_at=now() "
                    "WHERE job_id=%s AND stage=%s AND finished_at IS NULL",
                    (self.job_id, self.current_stage),
                )
            self._exec(
                "INSERT INTO job_stages (job_id, stage, status) VALUES (%s, %s, 'running') "
                "ON CONFLICT (job_id, stage) DO NOTHING",
                (self.job_id, stage),
            )
            self.current_stage = stage
        self._exec(
            "UPDATE job_stages SET pct=%s, message=%s WHERE job_id=%s AND stage=%s",
            (pct, message, self.job_id, stage),
        )

    def _transcript(self, ev: dict[str, Any]) -> None:
        """Store the exact spoken/caption text for a short so its script (e.g. Hindi grammar)
        can be reviewed afterwards. Keyed by job (video) + clip_index (short)."""
        narration = ev.get("narration") or ""
        lines = [str(s) for s in (ev.get("lines") or [])]
        self._exec(
            """
            INSERT INTO clip_transcripts (job_id, clip_index, lang, title, narration, lines,
                                          word_count)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (job_id, clip_index) DO UPDATE SET
                lang = EXCLUDED.lang, title = EXCLUDED.title, narration = EXCLUDED.narration,
                lines = EXCLUDED.lines, word_count = EXCLUDED.word_count
            """,
            (
                self.job_id,
                ev.get("index", 1),
                ev.get("lang") or "en",
                ev.get("title"),
                narration,
                lines,
                len(narration.split()),
            ),
        )

    def _clip(self, ev: dict[str, Any]) -> None:
        self._exec(
            """
            INSERT INTO clips (job_id, clip_index, title, file_name, url, duration_sec,
                               width, height, hashtags)
            VALUES (%s, %s, %s, %s, %s, %s, 1080, 1920, %s)
            ON CONFLICT (job_id, clip_index) DO NOTHING
            """,
            (
                self.job_id,
                ev.get("index"),
                ev.get("title"),
                ev.get("file"),
                ev.get("url"),
                ev.get("duration"),
                ev.get("hashtags") or [],
            ),
        )

    def _done(self, count: int) -> None:
        if self.current_stage:
            self._exec(
                "UPDATE job_stages SET status='succeeded', finished_at=now() "
                "WHERE job_id=%s AND stage=%s AND finished_at IS NULL",
                (self.job_id, self.current_stage),
            )
        self._exec(
            "UPDATE jobs SET status='succeeded', clips_generated=%s, finished_at=now() "
            "WHERE id=%s",
            (count, self.job_id),
        )

    def _error(self, message: str) -> None:
        if self.current_stage:
            self._exec(
                "UPDATE job_stages SET status='failed', finished_at=now() "
                "WHERE job_id=%s AND stage=%s AND finished_at IS NULL",
                (self.job_id, self.current_stage),
            )
        etype = message.split(":", 1)[0][:80] if ":" in message else None
        self._exec(
            "UPDATE jobs SET status='failed', failed_stage=%s, error_type=%s, "
            "error_message=%s, finished_at=now() WHERE id=%s",
            (self.current_stage, etype, message, self.job_id),
        )
        self._exec(
            "INSERT INTO job_errors (job_id, stage, error_type, error_message) "
            "VALUES (%s, %s, %s, %s)",
            (self.job_id, self.current_stage, etype, message),
        )

    def _maybe_clip_error(self, message: str) -> None:
        if "failed" in message.lower():
            self._exec(
                "INSERT INTO job_errors (job_id, stage, error_type, error_message) "
                "VALUES (%s, %s, 'render', %s)",
                (self.job_id, self.current_stage, message),
            )

    def _event(self, ev: dict[str, Any]) -> None:
        self._exec(
            "INSERT INTO job_events (job_id, event_type, stage, message, pct, payload) "
            "VALUES (%s, %s, %s, %s, %s, %s)",
            (
                self.job_id,
                ev.get("type"),
                ev.get("stage"),
                ev.get("label") or ev.get("message") or ev.get("title"),
                ev.get("pct"),
                json.dumps(ev),
            ),
        )

    def _exec(self, sql: str, params: tuple) -> None:
        if self._conn is None:
            return
        self._conn.execute(sql, params)

    @staticmethod
    def _warn(msg: str) -> None:
        print(f"[recorder] {msg}", file=sys.stderr)
