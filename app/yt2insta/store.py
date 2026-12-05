"""Remembers which videos were already handled (SQLite file in data/)."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS videos (
    video_id TEXT PRIMARY KEY,
    title TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL,            -- old | not_short | posted | failed
    attempts INTEGER NOT NULL DEFAULT 0,
    ig_media_id TEXT NOT NULL DEFAULT '',
    permalink TEXT NOT NULL DEFAULT '',
    error TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""

MAX_ATTEMPTS = 5


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def get(self, key: str, default: str = "") -> str:
        row = self.db.execute("SELECT value FROM kv WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else default

    def set(self, key: str, value: str) -> None:
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO kv (key, value) VALUES (?, ?)", (key, value))

    def video(self, video_id: str) -> sqlite3.Row | None:
        return self.db.execute("SELECT * FROM videos WHERE video_id = ?", (video_id,)).fetchone()

    def needs_work(self, video_id: str) -> bool:
        row = self.video(video_id)
        return row is None or (row["status"] == "failed" and row["attempts"] < MAX_ATTEMPTS)

    def mark(self, video_id: str, status: str, title: str = "", **fields: str) -> None:
        row = self.video(video_id)
        attempts = (row["attempts"] if row else 0) + (1 if status == "failed" else 0)
        values = {
            "title": title or (row["title"] if row else ""),
            "ig_media_id": fields.get("ig_media_id", ""),
            "permalink": fields.get("permalink", ""),
            "error": fields.get("error", ""),
        }
        with self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO videos (video_id, title, status, attempts, ig_media_id, permalink, error, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (video_id, values["title"], status, attempts, values["ig_media_id"], values["permalink"],
                 values["error"], _now()),
            )

    def history(self, limit: int = 30) -> list[sqlite3.Row]:
        return self.db.execute(
            "SELECT * FROM videos WHERE status != 'old' ORDER BY updated_at DESC LIMIT ?", (limit,)
        ).fetchall()
