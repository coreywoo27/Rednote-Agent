"""爬取调度:推荐流发现/笔记列表 → 帖子详情+图片 → 一级评论分页 → 子回复分页。

评论优先走签名 API(支持断点续爬);API 签名被拒(406/-1)时自动降级为
harvest 模式——在真实笔记页里滚动,捕获 SPA 自己发出的评论接口响应,
签名永不失效,代价是没有翻页游标、只能靠滚动触发。
"""

from __future__ import annotations

import logging
import random
import time
from urllib.parse import parse_qs, urlsplit

from .client import RiskControlError, SignatureError, XhsApiError
from .links import NoteRef, load_notes_file, resolve_note_ref
from .meta import _JS_STATE, FeedCard, extract_note_meta, note_page_url, parse_feed_cards
from .images import download_images
from .parser import parse_comment_page, parse_sub_page, page_cursor, has_at_symbol
from .store import Store

log = logging.getLogger("xhs_corpus")

# 连续多少页取不到新评论则视为翻页异常,提前收尾(has_more 不可靠的保险丝)
EMPTY_PAGE_FUSE = 2
# harvest:连续多少轮滚动无新增评论则收尾 / 总时长上限 / 一级评论软上限倍数
HARVEST_EMPTY_ROUNDS = 3
HARVEST_MAX_SECONDS = 180.0
HARVEST_TOP_CAP_MULTIPLIER = 3

# 滚动触发评论分页:窗口 + 页面内可滚动容器(评论面板是固定高度内滚)
_JS_HARVEST_SCROLL = """
() => {
  window.scrollBy(0, 600);
  const divs = document.querySelectorAll('div');
  for (let i = 0; i < divs.length && i < 300; i++) {
    const el = divs[i];
    if (el.scrollHeight > el.clientHeight + 100 &&
        /scroll|comment|note/i.test(el.className || '')) {
      el.scrollTop = el.scrollHeight;
    }
  }
}
"""


class Crawler:
    def __init__(
        self,
        store: Store,
        client,
        transport,
        images_dir=None,
        download_images: bool = True,
        user_agent: str = "",
        top_k: int = 20,
        min_note_likes: int = 0,
    ):
        self._store = store
        self._client = client
        self._transport = transport
        self._images_dir = images_dir
        self._download_images = download_images
        self._user_agent = user_agent
        self._top_k = max(1, top_k)
        self._min_note_likes = min_note_likes

    def run(
        self,
        notes_file: str | None = None,
        discover_limit: int = 0,
        channel: str = "homefeed_recommend",
    ) -> bool:
        """返回 False 表示因风控等原因提前终止(进度已保存)。

        notes_file 可为空:帖子来源改为推荐流发现(discover_limit 篇)。
        notes.txt 与推荐流可叠加,登记到同一张 notes 表去重。
        """
        if notes_file:
            refs = load_notes_file(notes_file)
            for ref in refs:
                if ref.needs_resolve:
                    ref = resolve_note_ref(ref, user_agent=self._transport.user_agent)
                    log.info("短链解析 → note_id=%s", ref.note_id)
                self._store.upsert_note(ref)
        if discover_limit > 0:
            try:
                added = self.discover_notes(discover_limit, channel)
                log.info("推荐流新登记 %d 篇(渠道 %s)", added, channel)
            except Exception as e:
                log.warning("推荐流发现失败(%s),继续处理已登记的笔记", e)

        pending = self._store.pending_notes()
        log.info("待爬笔记 %d 篇", len(pending))
        if not pending:
            log.info("没有待爬笔记:检查 feed_limit 配置,或在 notes.txt 里补充链接。")
        for i, note in enumerate(pending, 1):
            note_id = note["note_id"]
            if i > 1:
                time.sleep(random.uniform(2.0, 5.0))  # 篇间停顿,缓解评论接口累积压力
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

    # ---- 推荐流发现 ----

    def discover_notes(self, limit: int, channel: str) -> int:
        """打开推荐页,捕获 homefeed 响应并滚动加载,登记 note_id+xsec_token。

        min_note_likes > 0 时按卡片点赞数预筛,滚动到凑够 limit 篇爆款为止;
        卡片不带点赞数时退回"全部登记、详情阶段再筛"。已完结的笔记跳过,
        pending/error 的刷新 token。返回本次新登记的篇数。
        """
        page = self._transport.page
        if page is None:
            return 0
        found: dict[str, "FeedCard"] = {}  # note_id -> 卡片

        def collect(payload) -> None:
            for card in parse_feed_cards(payload):
                found.setdefault(card.note_id, card)

        def qualifying_count() -> int:
            if self._min_note_likes <= 0:
                return len(found)
            return sum(1 for c in found.values() if c.like_count >= self._min_note_likes)

        def on_response(resp):
            try:
                if resp.status == 200 and "homefeed" in resp.url:
                    collect(resp.json())
            except Exception:
                pass

        page.on("response", on_response)
        barren = 0
        try:
            page.goto(
                f"https://www.rednote.com/?channel_id={channel}",
                wait_until="domcontentloaded",
                timeout=30_000,
            )
            deadline = time.time() + 600.0  # 找爆款可能要刷很久
            while qualifying_count() < limit and time.time() < deadline:
                try:
                    collect(page.evaluate(_JS_STATE))
                except Exception:
                    pass
                if qualifying_count() >= limit:
                    break
                before = len(found)
                page.evaluate("window.scrollBy(0, Math.round(window.innerHeight * 1.5))")
                page.wait_for_timeout(int(random.uniform(2000, 4000)))
                barren = barren + 1 if len(found) == before else 0
                if barren >= 20:
                    log.warning("推荐流连续 %d 次滚动无新卡片,停止发现(候选 %d)", barren, len(found))
                    break
        finally:
            try:
                page.remove_listener("response", on_response)
            except Exception:
                pass

        # 卡片全部缺点赞数 → 预筛不可用,退回全量登记(详情阶段再筛)
        if self._min_note_likes > 0 and not any(c.like_count > 0 for c in found.values()):
            log.warning("推荐流卡片未携带点赞数,无法按 %d 赞预筛", self._min_note_likes)
            cards = list(found.values())
        else:
            cards = [
                c for c in found.values()
                if self._min_note_likes <= 0 or c.like_count >= self._min_note_likes
            ]
        log.info("推荐流候选 %d 篇,其中 ≥%d 赞 %d 篇", len(found), self._min_note_likes, len(cards))

        added = 0
        for card in cards:
            if added >= limit:
                break
            status = self._store.note_status(card.note_id)
            if status in ("done", "blocked", "skipped"):
                continue
            url = note_page_url(card.note_id)
            self._store.upsert_note(
                NoteRef(
                    raw=url, note_id=card.note_id, url=url,
                    xsec_token=card.xsec_token, xsec_source="pc_feed",
                )
            )
            added += 1
        return added

    # ---- 单篇笔记 ----

    def _crawl_note(self, note) -> None:
        note_id = note["note_id"]
        token = note["xsec_token"] or ""
        source = note["xsec_source"] or "pc_feed"
        if not self._ensure_note_meta(note_id, token, source):
            return  # 低于帖子点赞门槛,已标 skipped
        try:
            self._crawl_comments_api(note)
        except SignatureError as e:
            log.warning("笔记 %s API 签名被拒(%s),切换页面捕获(harvest)模式", note_id, e)
            captured = self._crawl_note_harvest(note_id, token, source)
            if self._store.count_comments(note_id) == 0 and not captured:
                # 页面加载了但评论请求一个都没来:多半被限流,标 error 留待下轮重试
                self._store.set_note_status(
                    note_id, "error", "harvest 未捕获到评论响应(可能被限流)"
                )
                log.warning("  笔记 %s 评论零捕获,标记 error 待重试", note_id)
                return
        self._store.set_note_status(note_id, "done")
        log.info("  笔记完成,评论+回复共 %d 条", self._store.count_comments(note_id))

    def _ensure_note_meta(self, note_id: str, token: str, source: str) -> bool:
        """帖子详情 + 图片(已采集过则跳过,保证重跑幂等)。

        返回 False 表示帖子低于 min_note_likes 门槛(已标 skipped,勿再采评论)。
        详情提取失败时返回 True(无法判断,保守继续采集)。
        """
        if self._store.get_note_meta(note_id) is not None:
            return True
        try:
            meta = extract_note_meta(
                self._transport, note_id, xsec_token=token, xsec_source=source
            )
        except Exception as e:
            log.warning("  帖子详情提取失败(%s),继续采集评论", e)
            return True
        if not meta:
            log.warning("  帖子详情不可得(状态与 DOM 均未解析出内容)")
            return True
        if self._min_note_likes > 0 and 0 < meta.like_count < self._min_note_likes:
            log.info("  帖子赞 %d < %d,跳过(非爆款)", meta.like_count, self._min_note_likes)
            self._store.set_note_status(
                note_id, "skipped", f"帖子赞 {meta.like_count} 低于阈值 {self._min_note_likes}"
            )
            return False
        if self._min_note_likes > 0 and meta.like_count == 0:
            # 卡片预筛说 ≥阈值、详情却解析出 0 → 字段没解析出来,视为未知,保守继续
            log.info("  帖子赞数解析为 0(字段未解析出),保守继续采集")
        log.info("  帖子详情(%s):%s", meta.source, meta.title or "(无标题)")
        self._store.upsert_note_meta(
            note_id, meta.title, meta.desc, meta.tags, meta.image_urls,
            note_like_count=meta.like_count, note_time=meta.note_time,
        )
        if self._download_images and meta.image_urls and self._images_dir:
            saved = download_images(
                note_id, meta.image_urls, self._images_dir, self._user_agent
            )
            if saved:
                self._store.set_image_list(note_id, saved)
        return True

    def _crawl_comments_api(self, note) -> None:
        """签名 API 分页采集(原主路径,支持断点续爬)。"""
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

    # ---- harvest 兜底:页面滚动 + 捕获 SPA 自然响应 ----

    def _crawl_note_harvest(self, note_id: str, token: str, source: str) -> bool:
        """在笔记页滚动,捕获 SPA 发出的评论响应;返回是否捕获到任何数据。"""
        page = self._transport.page
        if page is None:
            return False
        captured: list[tuple[str, str, dict]] = []  # (kind, url, payload)

        def on_response(resp):
            try:
                url = resp.url
                if resp.status != 200 or note_id not in url:
                    return
                if "/api/sns/web/v2/comment/page" in url:
                    captured.append(("top", url, resp.json()))
                elif "/api/sns/web/v2/comment/sub/page" in url:
                    captured.append(("sub", url, resp.json()))
            except Exception:
                pass

        page.on("response", on_response)
        captured_any = False
        try:
            try:
                page.goto(
                    note_page_url(note_id, token, source),
                    wait_until="domcontentloaded", timeout=30_000,
                )
            except Exception:
                pass
            page.wait_for_timeout(3000)  # 首屏评论触发
            deadline = time.time() + HARVEST_MAX_SECONDS
            top_cap = self._top_k * HARVEST_TOP_CAP_MULTIPLIER
            barren = 0
            last_total = self._store.count_comments(note_id)
            while time.time() < deadline:
                batch = captured[:]
                captured.clear()
                for kind, url, payload in batch:
                    captured_any = True
                    if kind == "top":
                        tops, inline_subs = parse_comment_page(payload, note_id)
                        self._store.insert_comments(tops)
                        self._store.insert_comments(inline_subs)
                    else:
                        root = (parse_qs(urlsplit(url).query).get("root_comment_id") or [""])[0]
                        if root:
                            self._store.insert_comments(
                                parse_sub_page(payload, note_id, root)
                            )
                total = self._store.count_comments(note_id)
                top_count = self._store.count_top_comments(note_id)
                log.info(
                    "  harvest:捕获 %d 个响应(库内累计 %d,一级 %d)",
                    len(batch), total, top_count,
                )
                if top_count >= top_cap:
                    log.info("  harvest:一级评论已达 %d 条上限,收尾", top_count)
                    break
                if total == last_total:
                    barren += 1
                    # 从未捕获到数据说明 SPA 没发请求,少等几轮就放弃
                    if barren >= HARVEST_EMPTY_ROUNDS or (not captured_any and barren >= 2):
                        break
                else:
                    barren = 0
                last_total = total
                page.evaluate(_JS_HARVEST_SCROLL)
                page.wait_for_timeout(int(random.uniform(2500, 5000)))
        finally:
            try:
                page.remove_listener("response", on_response)
            except Exception:
                pass
        if not captured_any:
            log.warning("  harvest 未捕获到任何评论响应(页面可能被拦截)")
        return captured_any
