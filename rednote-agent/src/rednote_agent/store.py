"""Audit records and atomic note claims; never used as model memory."""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import UTC, datetime
from pathlib import Path

from .schema import Decision, Note


def now() -> str:
    return datetime.now(UTC).isoformat()


class Store:
    def __init__(self, path: str):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, timeout=30)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS runs (
                run_id TEXT PRIMARY KEY, started TEXT NOT NULL, ended TEXT,
                mode TEXT NOT NULL, status TEXT NOT NULL, summary TEXT
            );
            CREATE TABLE IF NOT EXISTS attempts (
                scope TEXT NOT NULL, note_id TEXT NOT NULL, run_id TEXT NOT NULL,
                status TEXT NOT NULL, title TEXT NOT NULL DEFAULT '',
                decision TEXT, comment_id TEXT, error TEXT, updated TEXT NOT NULL,
                PRIMARY KEY (scope, note_id)
            );
        """)

    def start(self, mode: str) -> str:
        run_id = uuid.uuid4().hex
        with self.db:
            self.db.execute(
                "INSERT INTO runs VALUES (?, ?, NULL, ?, 'running', NULL)",
                (run_id, now(), mode),
            )
        return run_id

    def finish(self, run_id: str, status: str, summary: dict):
        with self.db:
            self.db.execute(
                "UPDATE runs SET ended=?,status=?,summary=? WHERE run_id=?",
                (now(), status, json.dumps(summary, ensure_ascii=False), run_id),
            )

    def claim(self, scope: str, note_id: str, run_id: str) -> bool:
        # Committed before processing, so crashes or simultaneous processes cannot duplicate writes.
        with self.db:
            cursor = self.db.execute(
                "INSERT OR IGNORE INTO attempts(scope,note_id,run_id,status,updated) "
                "VALUES (?, ?, ?, 'claimed', ?)",
                (scope, note_id, run_id, now()),
            )
        return cursor.rowcount == 1

    def update(
        self,
        scope: str,
        note_id: str,
        status: str,
        *,
        note: Note | None = None,
        decision: Decision | None = None,
        comment_id: str | None = None,
        error: str | None = None,
    ):
        with self.db:
            self.db.execute(
                "UPDATE attempts SET status=?,title=COALESCE(?,title),"
                "decision=COALESCE(?,decision),comment_id=COALESCE(?,comment_id),"
                "error=?,updated=? WHERE scope=? AND note_id=?",
                (
                    status,
                    note.title if note else None,
                    decision.model_dump_json() if decision else None,
                    comment_id,
                    error,
                    now(),
                    scope,
                    note_id,
                ),
            )

    def export(self, path: str):
        target = Path(path).expanduser().resolve()
        # Prevent an export from overwriting the active SQLite database.
        db_path = self.db.execute("PRAGMA database_list").fetchone()[2]
        if target == Path(db_path).resolve():
            raise ValueError("export target cannot be the database")
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("w", encoding="utf-8") as handle:
            for row in self.db.execute("SELECT * FROM attempts ORDER BY updated, note_id"):
                record = dict(row)
                if record["decision"]:
                    record["decision"] = json.loads(record["decision"])
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        return target

    def close(self):
        self.db.close()
