"""SQLite 存储:原始评论、笔记状态与断点进度。"""

from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path

from .parser import Comment, has_at_symbol, is_direct_reply
from .links import NoteRef

SCHEMA = """
CREATE TABLE IF NOT EXISTS notes (
    note_id     TEXT PRIMARY KEY,
    url         TEXT,
    xsec_token  TEXT,
    xsec_source TEXT,
    status      TEXT NOT NULL DEFAULT 'pending',
    error       TEXT,
    top_cursor  TEXT NOT NULL DEFAULT '',
    crawled_at  TEXT
);
CREATE TABLE IF NOT EXISTS comments (
    comment_id          TEXT PRIMARY KEY,
    note_id             TEXT NOT NULL,
    parent_id           TEXT,
    reply_to_comment_id TEXT,
    content             TEXT,
    user_id             TEXT,
    nickname            TEXT,
    ip_location         TEXT,
    like_count          INTEGER NOT NULL DEFAULT 0,
    create_time         INTEGER NOT NULL DEFAULT 0,
    raw                 TEXT,
    crawled_at          TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_comments_note   ON comments(note_id);
CREATE INDEX IF NOT EXISTS idx_comments_parent ON comments(parent_id);
CREATE TABLE IF NOT EXISTS root_progress (
    root_comment_id TEXT PRIMARY KEY,
    note_id         TEXT NOT NULL,
    sub_cursor      TEXT NOT NULL DEFAULT '',
    sub_done        INTEGER NOT NULL DEFAULT 0,
    updated_at      TEXT NOT NULL
);
"""


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


class Store:
    def __init__(self, db_path: str | Path):
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(db_path))
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    # ---- notes ----

    def upsert_note(self, ref: NoteRef) -> None:
        """登记笔记;已存在的笔记不覆盖状态与游标(保证断点续爬)。"""
        self.conn.execute(
            """
            INSERT INTO notes(note_id, url, xsec_token, xsec_source, status)
            VALUES(?, ?, ?, ?, 'pending')
            ON CONFLICT(note_id) DO UPDATE SET
                url = excluded.url,
                xsec_token = excluded.xsec_token,
                xsec_source = excluded.xsec_source
            """,
            (ref.note_id, ref.url or ref.raw, ref.xsec_token, ref.xsec_source),
        )
        self.conn.commit()

    def set_note_status(
        self, note_id: str, status: str, error: str | None = None
    ) -> None:
        self.conn.execute(
            "UPDATE notes SET status = ?, error = ?, crawled_at = ? WHERE note_id = ?",
            (status, error, _now(), note_id),
        )
        self.conn.commit()

    def set_top_cursor(self, note_id: str, cursor: str) -> None:
        self.conn.execute(
            "UPDATE notes SET top_cursor = ? WHERE note_id = ?", (cursor, note_id)
        )
        self.conn.commit()

    def pending_notes(self) -> list[sqlite3.Row]:
        """待爬取(含上次出错的)笔记,error/blocked 状态不自动重试。"""
        return self.conn.execute(
            "SELECT note_id, url, xsec_token, xsec_source, top_cursor FROM notes "
            "WHERE status IN ('pending', 'error') ORDER BY rowid"
        ).fetchall()

    def note_status(self, note_id: str) -> str | None:
        row = self.conn.execute(
            "SELECT status FROM notes WHERE note_id = ?", (note_id,)
        ).fetchone()
        return row["status"] if row else None

    # ---- comments ----

    def insert_comments(self, comments: list[Comment]) -> int:
        """按主键去重写入,返回实际新增条数。"""
        if not comments:
            return 0
        now = _now()
        before = self.conn.total_changes
        # 根评论先入库，子评论必须找到同篇笔记中已接受的根评论。
        for c in sorted(comments, key=lambda c: c.parent_id is not None):
            if has_at_symbol(c.content):
                continue
            if c.parent_id is not None:
                if not is_direct_reply(c.parent_id, c.comment_id, c.reply_to_comment_id, c.raw):
                    continue
                parent = self.conn.execute(
                    "SELECT content FROM comments WHERE comment_id = ? AND note_id = ? AND parent_id IS NULL",
                    (c.parent_id, c.note_id),
                ).fetchone()
                if parent is None or has_at_symbol(parent["content"] or ""):
                    continue
            # 内联预览单独审核，不把未通过规则的回复藏进根评论 raw。
            raw = {key: value for key, value in c.raw.items() if key != "sub_comments"}
            self.conn.execute(
                "INSERT OR IGNORE INTO comments("
                "comment_id, note_id, parent_id, reply_to_comment_id, content,"
                " user_id, nickname, ip_location, like_count, create_time, raw, crawled_at"
                ") VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (c.comment_id, c.note_id, c.parent_id, c.reply_to_comment_id,
                 c.content, c.user_id, c.nickname, c.ip_location, c.like_count,
                 c.create_time, json.dumps(raw, ensure_ascii=False), now),
            )
        self.conn.commit()
        return self.conn.total_changes - before

    def count_comments(self, note_id: str | None = None) -> int:
        if note_id:
            row = self.conn.execute(
                "SELECT COUNT(*) AS n FROM comments WHERE note_id = ?", (note_id,)
            ).fetchone()
        else:
            row = self.conn.execute("SELECT COUNT(*) AS n FROM comments").fetchone()
        return row["n"]

    # ---- root_progress(子回复断点)----

    def upsert_root(
        self, root_id: str, note_id: str, cursor: str, done: bool
    ) -> None:
        self.conn.execute(
            """
            INSERT INTO root_progress(root_comment_id, note_id, sub_cursor, sub_done, updated_at)
            VALUES(?, ?, ?, ?, ?)
            ON CONFLICT(root_comment_id) DO UPDATE SET
                sub_cursor = excluded.sub_cursor,
                sub_done = excluded.sub_done,
                updated_at = excluded.updated_at
            """,
            (root_id, note_id, cursor, int(done), _now()),
        )
        self.conn.commit()

    def done_root_ids(self, note_id: str) -> set[str]:
        return {
            row["root_comment_id"]
            for row in self.conn.execute(
                "SELECT root_comment_id FROM root_progress "
                "WHERE note_id = ? AND sub_done = 1",
                (note_id,),
            )
        }

    def root_cursor(self, root_id: str) -> str:
        """未完成子回复线程的续爬游标;无记录返回 ''。"""
        row = self.conn.execute(
            "SELECT sub_cursor, sub_done FROM root_progress WHERE root_comment_id = ?",
            (root_id,),
        ).fetchone()
        if row and not row["sub_done"]:
            return row["sub_cursor"]
        return ""
