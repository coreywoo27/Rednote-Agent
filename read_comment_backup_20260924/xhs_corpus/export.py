"""从 SQLite 导出语料:pairs 模式(评论配对)/ notes 模式(帖子+高赞评论)。"""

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


# notes 模式:帖子 + 本地图片路径 + 点赞最高的 K 条一级评论
NOTE_SQL = """
SELECT n.note_id                                  AS note_id,
       m.title                                    AS title,
       m.desc                                     AS desc,
       m.tags                                     AS tags,
       m.image_list                               AS image_list,
       m.note_like_count                          AS note_like_count,
       m.note_time                                AS note_time
FROM notes n
LEFT JOIN note_meta m ON m.note_id = n.note_id
WHERE n.status = 'done'
  AND (m.note_id IS NOT NULL
       OR EXISTS(SELECT 1 FROM comments c WHERE c.note_id = n.note_id))
ORDER BY n.rowid
"""


def _load_json_list(text) -> list:
    try:
        data = json.loads(text) if text else []
    except (ValueError, TypeError):
        return []
    return data if isinstance(data, list) else []


def export_notes(
    db_path: str | Path, out_path: str | Path, top_k: int = 20, min_comment_likes: int = 0
) -> dict:
    """每帖一行 JSON:标题/正文/标签/图片 + 点赞最高的 top_k 条一级评论。

    min_comment_likes > 0 时只保留点赞达标的评论(如 1000+:只导出爆款评论);
    image_list 里是下载后的本地路径(未开启下载时是原始 URL),原样输出。
    """
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(NOTE_SQL).fetchall()
        out = Path(out_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        stats = {
            "notes": len(rows), "written": 0, "comments": 0, "no_meta": 0,
            "no_text": 0, "below_likes": 0,
        }
        with out.open("w", encoding="utf-8") as f:
            for row in rows:
                # 多取一倍再过滤:纯表情/低于点赞阈值的一级评论不占 top-k 名额
                # (按赞降序取前 top_k*2,达标评论必然全部位于该切片内)
                candidates = conn.execute(
                    """
                    SELECT comment_id, content, like_count, create_time,
                           ip_location, nickname
                    FROM comments
                    WHERE note_id = ? AND parent_id IS NULL
                    ORDER BY like_count DESC, create_time ASC
                    LIMIT ?
                    """,
                    (row["note_id"], top_k * 2),
                ).fetchall()
                tops = []
                for c in candidates:
                    if not has_text_content(c["content"] or ""):
                        stats["no_text"] += 1
                    elif min_comment_likes > 0 and c["like_count"] < min_comment_likes:
                        stats["below_likes"] += 1
                    else:
                        tops.append(c)
                    if len(tops) >= top_k:
                        break
                if row["title"] is None:
                    stats["no_meta"] += 1
                record = {
                    "note_id": row["note_id"],
                    "title": row["title"] or "",
                    "desc": row["desc"] or "",
                    "tags": _load_json_list(row["tags"]),
                    "images": _load_json_list(row["image_list"]),
                    "note_like_count": row["note_like_count"] or 0,
                    "note_time": row["note_time"] or 0,
                    "top_comments": [
                        {
                            "comment_id": c["comment_id"],
                            "content": c["content"] or "",
                            "like_count": c["like_count"],
                            "create_time": c["create_time"],
                            "ip_location": c["ip_location"] or "",
                            "nickname": c["nickname"] or "",
                        }
                        for c in tops
                    ],
                }
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
                stats["written"] += 1
                stats["comments"] += len(tops)
        return stats
    finally:
        conn.close()
