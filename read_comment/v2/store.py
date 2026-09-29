# encoding: utf-8
"""SQLite 存储:笔记与一级评论,支持去重、断点续爬与 AI 筛选状态。"""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path

_SCHEMA = """
CREATE TABLE IF NOT EXISTS notes (
    note_id         TEXT PRIMARY KEY,
    xsec_token      TEXT NOT NULL DEFAULT '',
    note_url        TEXT NOT NULL DEFAULT '',
    title           TEXT NOT NULL DEFAULT '',
    note_desc       TEXT NOT NULL DEFAULT '',
    tags            TEXT NOT NULL DEFAULT '[]',
    images          TEXT NOT NULL DEFAULT '[]',
    video           TEXT NOT NULL DEFAULT '',
    liked_count     INTEGER NOT NULL DEFAULT 0,
    collected_count INTEGER NOT NULL DEFAULT 0,
    comment_count   INTEGER NOT NULL DEFAULT 0,
    share_count     INTEGER NOT NULL DEFAULT 0,
    user_id         TEXT NOT NULL DEFAULT '',
    nickname        TEXT NOT NULL DEFAULT '',
    note_type       TEXT NOT NULL DEFAULT '',
    status          TEXT NOT NULL DEFAULT 'pending',
    error           TEXT NOT NULL DEFAULT '',
    comment_cursor  TEXT NOT NULL DEFAULT '',
    comments_done   INTEGER NOT NULL DEFAULT 0,
    ai_status       TEXT NOT NULL DEFAULT 'pending',
    ai_reason       TEXT NOT NULL DEFAULT '',
    created_at      REAL NOT NULL,
    updated_at      REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS comments (
    comment_id  TEXT PRIMARY KEY,
    note_id     TEXT NOT NULL,
    content     TEXT NOT NULL DEFAULT '',
    like_count  INTEGER NOT NULL DEFAULT 0,
    nickname    TEXT NOT NULL DEFAULT '',
    user_id     TEXT NOT NULL DEFAULT '',
    ip_location TEXT NOT NULL DEFAULT '',
    create_time INTEGER,
    ai_status   TEXT NOT NULL DEFAULT 'pending',
    ai_reason   TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_notes_status ON notes(status);
CREATE INDEX IF NOT EXISTS idx_comments_note ON comments(note_id, like_count DESC);
"""

_MIGRATIONS = [
    ("notes", "ai_status", "ALTER TABLE notes ADD COLUMN ai_status TEXT NOT NULL DEFAULT 'pending'"),
    ("notes", "ai_reason", "ALTER TABLE notes ADD COLUMN ai_reason TEXT NOT NULL DEFAULT ''"),
    ("comments", "ai_status", "ALTER TABLE comments ADD COLUMN ai_status TEXT NOT NULL DEFAULT 'pending'"),
    ("comments", "ai_reason", "ALTER TABLE comments ADD COLUMN ai_reason TEXT NOT NULL DEFAULT ''"),
]


class Store:
    def __init__(self, db_path: str):
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(db_path)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(_SCHEMA)
        self._migrate()
        self._conn.commit()

    def _migrate(self) -> None:
        for table, column, ddl in _MIGRATIONS:
            columns = {row[1] for row in self._conn.execute(f"PRAGMA table_info({table})")}
            if column not in columns:
                self._conn.execute(ddl)

    def close(self) -> None:
        self._conn.close()

    # ---- 笔记 ----

    def upsert_feed_note(self, note_id: str, xsec_token: str, title: str,
                         liked_count: int, note_type: str) -> None:
        now = time.time()
        self._conn.execute(
            """
            INSERT INTO notes (note_id, xsec_token, title, liked_count, note_type,
                               status, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, 'pending', ?, ?)
            ON CONFLICT(note_id) DO UPDATE SET
                xsec_token = excluded.xsec_token,
                title = excluded.title,
                liked_count = excluded.liked_count,
                updated_at = excluded.updated_at
            """,
            (note_id, xsec_token, title, liked_count, note_type, now, now),
        )
        self._conn.commit()

    def get_note(self, note_id: str):
        return self._conn.execute(
            "SELECT * FROM notes WHERE note_id = ?", (note_id,)
        ).fetchone()

    def pending_notes(self) -> list:
        return self._conn.execute(
            "SELECT * FROM notes WHERE status IN ('pending', 'detail_ok', 'error') "
            "ORDER BY created_at"
        ).fetchall()

    def set_note_detail(self, note_id: str, title: str, note_desc: str, tags: str,
                        images: str, video: str, liked_count: int,
                        collected_count: int, comment_count: int, share_count: int,
                        user_id: str, nickname: str, note_type: str,
                        note_url: str) -> None:
        self._conn.execute(
            """
            UPDATE notes SET
                title = ?, note_desc = ?, tags = ?, images = ?, video = ?,
                liked_count = ?, collected_count = ?, comment_count = ?, share_count = ?,
                user_id = ?, nickname = ?, note_type = ?, note_url = ?,
                status = 'detail_ok', error = '', updated_at = ?
            WHERE note_id = ?
            """,
            (title, note_desc, tags, images, video, liked_count, collected_count,
             comment_count, share_count, user_id, nickname, note_type, note_url,
             time.time(), note_id),
        )
        self._conn.commit()

    def set_note_status(self, note_id: str, status: str, error: str = "") -> None:
        self._conn.execute(
            "UPDATE notes SET status = ?, error = ?, updated_at = ? WHERE note_id = ?",
            (status, error, time.time(), note_id),
        )
        self._conn.commit()

    def set_comment_progress(self, note_id: str, cursor: str, done: bool) -> None:
        self._conn.execute(
            "UPDATE notes SET comment_cursor = ?, comments_done = ?, updated_at = ? "
            "WHERE note_id = ?",
            (cursor, 1 if done else 0, time.time(), note_id),
        )
        self._conn.commit()

    # ---- AI 筛选 ----

    def ai_pending_notes(self, retry_failed: bool = False) -> list:
        statuses = "('pending', 'ai_fail')" if retry_failed else "('pending')"
        return self._conn.execute(
            f"SELECT * FROM notes WHERE status = 'done' AND ai_status IN {statuses} "
            "ORDER BY created_at"
        ).fetchall()

    def set_note_ai_status(self, note_id: str, ai_status: str, ai_reason: str = "") -> None:
        self._conn.execute(
            "UPDATE notes SET ai_status = ?, ai_reason = ?, updated_at = ? WHERE note_id = ?",
            (ai_status, ai_reason, time.time(), note_id),
        )
        self._conn.commit()

    def set_comment_ai_status(self, comment_id: str, ai_status: str, ai_reason: str = "") -> None:
        self._conn.execute(
            "UPDATE comments SET ai_status = ?, ai_reason = ? WHERE comment_id = ?",
            (ai_status, ai_reason, comment_id),
        )
        self._conn.commit()

    def get_note_comments(self, note_id: str) -> list:
        return self._conn.execute(
            "SELECT * FROM comments WHERE note_id = ? ORDER BY like_count DESC",
            (note_id,),
        ).fetchall()


    def insert_comments(self, rows: list) -> int:
        if not rows:
            return 0
        cursor = self._conn.executemany(
            """
            INSERT OR IGNORE INTO comments
                (comment_id, note_id, content, like_count, nickname,
                 user_id, ip_location, create_time)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            rows,
        )
        self._conn.commit()
        return cursor.rowcount if cursor.rowcount and cursor.rowcount > 0 else 0

    def count_comments(self, note_id: str) -> int:
        row = self._conn.execute(
            "SELECT COUNT(*) AS n FROM comments WHERE note_id = ?", (note_id,)
        ).fetchone()
        return int(row["n"])

    # ---- 导出 ----

    def exportable_notes(self, min_note_likes: int) -> list:
        return self._conn.execute(
            "SELECT * FROM notes WHERE status = 'done' AND liked_count > ? "
            "AND ai_status = 'pass' ORDER BY liked_count DESC",
            (min_note_likes,),
        ).fetchall()

    def top_comments(self, note_id: str, min_comment_likes: int, top_k: int) -> list:
        return self._conn.execute(
            "SELECT * FROM comments WHERE note_id = ? AND like_count > ? "
            "AND ai_status = 'pass' ORDER BY like_count DESC LIMIT ?",
            (note_id, min_comment_likes, top_k),
        ).fetchall()


