# encoding: utf-8
"""导出 LlamaFactory ShareGPT 格式训练数据。

每条数据 = 一个语境(帖子内容+图片) + 一条 AI 通过的有趣评论(附赞数)。
同一语境产出 K 条数据(每条一条不同的评论),让模型学习回复多样性。

输出格式:

    {"conversations": [{"from": "human", "value": "语境"}, {"from": "gpt", "value": "评论 (赞:N)"}]}
"""

from __future__ import annotations

import json
from pathlib import Path

from .store import Store


def export_training_pairs(store: Store, out_path: str, min_note_likes: int,
                          min_comment_likes: int, top_k: int,
                          note_context: bool = True) -> int:
    """导出 ShareGPT 格式训练数据;返回生成的对话条数。"""
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    total = 0
    with open(out_path, "w", encoding="utf-8") as handle:
        for note in store.exportable_notes(min_note_likes):
            comments = store.top_comments(
                note["note_id"], min_comment_likes, top_k
            )
            if not comments:
                continue
            context = _build_note_context(note, note["images"])
            for row in comments:
                reply = row["content"]
                if row["like_count"]:
                    reply = f"{reply} (赞:{row['like_count']})"
                record = {
                    "conversations": [
                        {"from": "human", "value": context},
                        {"from": "gpt", "value": reply},
                    ]
                }
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
                total += 1
    return total


def _build_note_context(note, images_json: str) -> str:
    """把帖子拼成一段自然的语境文本,包含标题、正文、标签和图片链接。"""
    parts = []
    title = (note["title"] or "").strip()
    desc = (note["note_desc"] or "").strip()
    if title and title != "(无标题)":
        parts.append(title)
    if desc:
        parts.append(desc)
    tags = json.loads(note["tags"] or "[]")
    if tags:
        parts.append(" ".join(f"#{tag}" for tag in tags[:5]))
    images = json.loads(images_json or "[]")
    if images:
        parts.append("[图片: " + ", ".join(images[:3]) + "]")
    return "\n".join(parts) if parts else "(帖子内容为空)"
