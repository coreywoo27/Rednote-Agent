# encoding: utf-8
"""导出 JSONL:每行一篇帖子,附点赞最高的一级评论。"""

from __future__ import annotations

import json
from pathlib import Path

from .store import Store


def export_jsonl(store: Store, out_path: str, min_note_likes: int,
                 min_comment_likes: int, top_k: int) -> int:
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    exported = 0
    with open(out_path, "w", encoding="utf-8") as handle:
        for note in store.exportable_notes(min_note_likes):
            record = {
                "note_id": note["note_id"],
                "note_url": note["note_url"],
                "title": note["title"],
                "desc": note["note_desc"],
                "tags": json.loads(note["tags"] or "[]"),
                "images": json.loads(note["images"] or "[]"),
                "video": note["video"] or None,
                "liked_count": note["liked_count"],
                "collected_count": note["collected_count"],
                "comment_count": note["comment_count"],
                "share_count": note["share_count"],
                "nickname": note["nickname"],
                "user_id": note["user_id"],
                "top_comments": [
                    {
                        "comment_id": row["comment_id"],
                        "content": row["content"],
                        "like_count": row["like_count"],
                        "nickname": row["nickname"],
                        "user_id": row["user_id"],
                        "ip_location": row["ip_location"],
                        "create_time": row["create_time"],
                    }
                    for row in store.top_comments(
                        note["note_id"], min_comment_likes, top_k
                    )
                ],
            }
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
            exported += 1
    return exported
