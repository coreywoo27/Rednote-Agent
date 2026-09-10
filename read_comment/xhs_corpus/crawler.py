"""爬取调度:笔记列表 → 一级评论分页 → 子回复分页,支持断点续爬。"""

from __future__ import annotations

import logging

from .client import RiskControlError, XhsApiError
from .links import load_notes_file, resolve_note_ref
from .parser import parse_comment_page, parse_sub_page, page_cursor, has_at_symbol
from .store import Store

log = logging.getLogger("xhs_corpus")

# 连续多少页取不到新评论则视为翻页异常,提前收尾(has_more 不可靠的保险丝)
EMPTY_PAGE_FUSE = 2


class Crawler:
    def __init__(self, store: Store, client, transport):
        self._store = store
        self._client = client
        self._transport = transport

    def run(self, notes_file: str) -> bool:
        """返回 False 表示因风控等原因提前终止(进度已保存)。"""
        refs = load_notes_file(notes_file)
        resolved = []
        for ref in refs:
            if ref.needs_resolve:
                ref = resolve_note_ref(ref, user_agent=self._transport.user_agent)
                log.info("短链解析 → note_id=%s", ref.note_id)
            resolved.append(ref)
        for ref in resolved:
            self._store.upsert_note(ref)

        pending = self._store.pending_notes()
        log.info("待爬笔记 %d 篇", len(pending))
        for i, note in enumerate(pending, 1):
            note_id = note["note_id"]
            log.info("[%d/%d] 笔记 %s", i, len(pending), note_id)
            try:
                self._crawl_note(note)
            except RiskControlError:
                self._store.set_note_status(note_id, "blocked", "461 风控")
                log.warning(
                    "触发风控,本次运行提前结束(进度已保存)。"
                    "等待 5-10 分钟后重新运行 crawl 即可从断点继续。"
                )
                return False
            except XhsApiError as e:
                log.error("笔记 %s 失败(code=%s):%s → 跳过", note_id, e.code, e)
                self._store.set_note_status(note_id, "error", str(e))
        log.info("全部笔记处理完毕。运行 export 可导出语料。")
        return True

    # ---- 内部 ----

    def _crawl_note(self, note) -> None:
        note_id = note["note_id"]
        token = note["xsec_token"] or ""
        source = note["xsec_source"] or "pc_search"
        cursor = note["top_cursor"] or ""
        done_roots = self._store.done_root_ids(note_id)
        empty_streak = 0
        while True:
            payload = self._client.get_top_comments(note_id, token, source, cursor)
            tops, inline_subs = parse_comment_page(payload, note_id)
            added = self._store.insert_comments(tops)
            added += self._store.insert_comments(inline_subs)
            new_cursor, has_more = page_cursor(payload)
            self._store.set_top_cursor(note_id, new_cursor)
            empty_streak = empty_streak + 1 if not tops else 0
            log.info(
                "  一级评论:取到 %d 条(新增 %d,库内累计 %d)",
                len(tops), added, self._store.count_comments(note_id),
            )
            for top in tops:
                if has_at_symbol(top.content):
                    continue
                sub_count = int(top.raw.get("sub_comment_count") or 0)
                if sub_count > 0 and top.comment_id not in done_roots:
                    self._crawl_sub_thread(note_id, top, token)
                    done_roots.add(top.comment_id)
            finished = (not has_more) or (not new_cursor) or empty_streak >= EMPTY_PAGE_FUSE
            if finished:
                break
            cursor = new_cursor
        self._store.set_note_status(note_id, "done")
        log.info("  笔记完成,评论+回复共 %d 条", self._store.count_comments(note_id))

    def _crawl_sub_thread(self, note_id: str, top, token: str) -> None:
        root_id = top.comment_id
        cursor = self._store.root_cursor(root_id)  # 断点续爬
        empty_streak = 0
        while True:
            payload = self._client.get_sub_comments(note_id, root_id, token, cursor)
            subs = parse_sub_page(payload, note_id, root_id)
            added = self._store.insert_comments(subs)
            new_cursor, has_more = page_cursor(payload)
            empty_streak = empty_streak + 1 if not subs else 0
            finished = (not has_more) or (not new_cursor) or empty_streak >= EMPTY_PAGE_FUSE
            self._store.upsert_root(root_id, note_id, "" if finished else new_cursor, finished)
            log.info("    回复线程 %s:取到 %d 条(新增 %d)", root_id, len(subs), added)
            if finished:
                return
            cursor = new_cursor
