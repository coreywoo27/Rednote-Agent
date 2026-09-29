# encoding: utf-8
"""AI 筛选:按 prompt.md 标准调用 OpenAI 兼容 API,逐篇判定笔记与评论质量。

不依赖 openai SDK,直接用标准库 urllib 调 /chat/completions 接口,
兼容 DeepSeek / Qwen(DashScope) / GLM / OpenAI 等所有 OpenAI 格式服务。
"""

from __future__ import annotations

import json
import random
import re
import time
import urllib.error
import urllib.request
from pathlib import Path

from loguru import logger

from .store import Store

_JSON_BLOCK_RE = re.compile(r"\{.*\}", re.DOTALL)

SYSTEM_PROMPT_FALLBACK = "你是小红书语料质量审核员,请判断帖子和评论是否适合作为训练数据。"


def load_prompt(path: str) -> str:
    prompt_path = Path(path)
    if not prompt_path.is_file():
        logger.warning("prompt 文件 {} 不存在,使用内置兜底标准", path)
        return SYSTEM_PROMPT_FALLBACK
    return prompt_path.read_text(encoding="utf-8")


def _extract_json(text: str) -> dict:
    match = _JSON_BLOCK_RE.search(text)
    if not match:
        raise ValueError("AI 响应中未找到 JSON")
    return json.loads(match.group())


class AiFilter:
    def __init__(self, api_base: str, api_key: str, model: str,
                 prompt: str, store: Store, cfg):
        self._api_base = api_base.rstrip("/")
        self._api_key = api_key
        self._model = model
        self._prompt = prompt
        self._store = store
        self._cfg = cfg

    def run(self, retry_failed: bool = False) -> int:
        """处理库内待筛选笔记;返回处理篇数。"""
        pending = self._store.ai_pending_notes(retry_failed)
        logger.info("待 AI 筛选笔记 {} 篇", len(pending))
        processed = 0
        for index, note in enumerate(pending, 1):
            note_id = note["note_id"]
            logger.info("[{}/{}] AI 筛选 {}", index, len(pending), note_id)
            try:
                self._filter_note(note)
                processed += 1
            except Exception as error:
                logger.exception("笔记 {} AI 筛选失败: {}", note_id, error)
                self._store.set_note_ai_status(note_id, "ai_fail", str(error)[:300])
                continue
            self._sleep()
        logger.info("AI 筛选完成,处理 {} 篇", processed)
        return processed

    def _filter_note(self, note) -> None:
        note_id = note["note_id"]
        comments = self._store.get_note_comments(note_id)[:self._cfg.top_k]
        user_message = self._build_user_message(note, comments)
        result = self._call_ai(user_message)
        self._apply_result(note_id, result)

    def _build_user_message(self, note, comments: list) -> str:
        note_payload = {
            "note_id": note["note_id"],
            "title": note["title"],
            "desc": note["note_desc"],
            "tags": json.loads(note["tags"] or "[]"),
            "liked_count": note["liked_count"],
        }
        comments_payload = [
            {
                "comment_id": row["comment_id"],
                "content": row["content"],
                "like_count": row["like_count"],
            }
            for row in comments
        ]
        return json.dumps(
            {"note": note_payload, "comments": comments_payload},
            ensure_ascii=False,
        )

    def _call_ai(self, user_message: str, max_retries: int = 3) -> dict:
        url = f"{self._api_base}/chat/completions"
        payload = json.dumps({
            "model": self._model,
            "messages": [
                {"role": "system", "content": self._prompt},
                {"role": "user", "content": user_message},
            ],
            "temperature": 0,
        }).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self._api_key}",
        }
        for attempt in range(1, max_retries + 1):
            try:
                request = urllib.request.Request(url, data=payload, headers=headers, method="POST")
                with urllib.request.urlopen(request, timeout=60) as response:
                    body = json.loads(response.read().decode("utf-8"))
                content = body["choices"][0]["message"]["content"] or ""
                return _extract_json(content)
            except (urllib.error.URLError, urllib.error.HTTPError, KeyError, IndexError) as error:
                if attempt >= max_retries:
                    raise
                logger.warning("API 调用失败(第 {} 次): {},重试中…", attempt, error)
                time.sleep(2 * attempt)
        raise RuntimeError("unreachable")

    def _apply_result(self, note_id: str, result: dict) -> None:
        note_pass = result.get("note_pass", False)
        note_reason = str(result.get("note_reason", ""))
        self._store.set_note_ai_status(note_id, "pass" if note_pass else "fail", note_reason)
        comment_results = result.get("comment_results") or []
        for item in comment_results:
            comment_id = str(item.get("comment_id", ""))
            if not comment_id:
                continue
            comment_pass = item.get("pass", False)
            comment_reason = str(item.get("reason", ""))
            self._store.set_comment_ai_status(comment_id, "pass" if comment_pass else "fail", comment_reason)
        passed = sum(1 for item in comment_results if item.get("pass"))
        logger.info(
            "  结果: 帖子={}, 评论通过 {}/{}",
            "pass" if note_pass else "fail", passed, len(comment_results),
        )

    def _sleep(self) -> None:
        time.sleep(random.uniform(self._cfg.ai_interval_min, self._cfg.ai_interval_max))


