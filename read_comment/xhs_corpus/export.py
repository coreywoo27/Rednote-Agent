"""从 SQLite 导出 (comment, reply) 一一配对的 JSONL 语料。"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from .parser import clean_text, has_text_content, has_at_symbol, is_direct_reply

# 每条一级评论的每条回复一行;元数据随样本输出,便于事后筛选/重新配对
PAIR_SQL = """
SELECT c.comment_id          AS reply_id,
       c.content             AS reply_content,
       c.like_count          AS reply_like,
       c.create_time         AS reply_time,
       c.ip_location         AS reply_ip,
       c.reply_to_comment_id AS reply_to,
       c.parent_id           AS root_id,
       c.raw                 AS reply_raw,
       p.content             AS parent_content,
       p.like_count          AS parent_like,
       p.note_id             AS note_id
FROM comments c
JOIN comments p
  ON p.comment_id = c.parent_id AND p.note_id = c.note_id
WHERE c.parent_id IS NOT NULL AND p.parent_id IS NULL
ORDER BY p.note_id, p.create_time, c.create_time
"""


def export_corpus(db_path: str | Path, out_path: str | Path, min_len: int = 2) -> dict:
    """导出语料,返回统计:写入条数与各类过滤条数。"""
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(PAIR_SQL).fetchall()
    finally:
        conn.close()

    stats = {
        "pairs": len(rows),
        "written": 0,
        "no_text": 0,
        "at_symbol": 0,
        "unconfirmed_reply": 0,
        "too_short": 0,
        "duplicate": 0,
    }
    seen: set[tuple[str, str]] = set()
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8") as f:
        for r in rows:
            inp = clean_text(r["parent_content"] or "")
            outp = clean_text(r["reply_content"] or "")
            if has_at_symbol(inp) or has_at_symbol(outp):
                stats["at_symbol"] += 1
                continue
            try:
                raw = json.loads(r["reply_raw"] or "{}")
            except (ValueError, TypeError):
                raw = None
            if not isinstance(raw, dict) or not is_direct_reply(r["root_id"], r["reply_id"], r["reply_to"], raw):
                stats["unconfirmed_reply"] += 1
                continue
            if not has_text_content(inp) or not has_text_content(outp):
                stats["no_text"] += 1
                continue
            if len(inp) < min_len or len(outp) < min_len:
                stats["too_short"] += 1
                continue
            key = (inp, outp)
            if key in seen:
                stats["duplicate"] += 1
                continue
            seen.add(key)
            record = {
                "input": inp,
                "output": outp,
                "note_id": r["note_id"],
                "root_comment_id": r["root_id"],
                "reply_id": r["reply_id"],
                "reply_to_comment_id": r["reply_to"],
                "input_like_count": r["parent_like"],
                "reply_like_count": r["reply_like"],
                "reply_time": r["reply_time"],
                "reply_ip_location": r["reply_ip"],
            }
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
            stats["written"] += 1
    return stats
