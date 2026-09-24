# encoding: utf-8
"""爬取调度:推荐流发现 → 笔记详情 → 一级评论(断点续爬)。

复用 Spider_XHS 的纯 API 签名层(无浏览器、无 Playwright),
结合 RedNote-Codex 的点赞门槛筛选、SQLite 断点与 461 风控熔断。
"""

from __future__ import annotations

import json
import random
import time

from loguru import logger

from .store import Store


class RiskControlError(RuntimeError):
    """461 风控:立即停机,冷却后可从断点续爬。"""


def parse_likes(value) -> int:
    """把 '123' / '1.2万' / '10万+' / 123 归一为 int。"""
    if value is None:
        return 0
    if isinstance(value, (int, float)):
        return int(value)
    text = str(value).strip().replace("+", "")
    if not text:
        return 0
    try:
        if text.endswith("万"):
            return int(float(text[:-1]) * 10000)
        return int(float(text))
    except ValueError:
        return 0


class Pipeline:
    def __init__(self, apis, store: Store, cfg):
        self._apis = apis
        self._store = store
        self._cfg = cfg

    # ---- 对外入口 ----

    def discover(self) -> int:
        """从首页推荐流登记点赞超过门槛的帖子(登记数量上限 feed_limit)。"""
        cfg = self._cfg
        cursor_score, refresh_type, note_index = "", 1, 0
        registered = 0
        seen = set()
        while registered < cfg.feed_limit:
            self._sleep()
            success, msg, res = self._apis.get_homefeed_recommend(
                cfg.feed_channel, cursor_score, refresh_type, note_index
            )
            if not success:
                self._check_risk_control(success, res, msg)
                logger.warning("homefeed 请求失败,提前结束发现: {}", msg)
                break
            data = (res or {}).get("data") or {}
            items = data.get("items") or []
            if not items:
                break
            for item in items:
                model_type = item.get("model_type")
                if model_type and model_type != "note":
                    continue
                card = item.get("note_card") or {}
                note_id = card.get("note_id") or item.get("id")
                if not note_id or note_id in seen:
                    continue
                seen.add(note_id)
                liked = parse_likes((card.get("interact_info") or {}).get("liked_count"))
                if liked <= cfg.min_note_likes:
                    continue
                self._store.upsert_feed_note(
                    note_id=note_id,
                    xsec_token=item.get("xsec_token") or "",
                    title=card.get("display_title") or "",
                    liked_count=liked,
                    note_type=card.get("type") or "",
                )
                registered += 1
                if registered >= cfg.feed_limit:
                    break
            next_cursor = data.get("cursor_score") or ""
            refresh_type, note_index = 3, note_index + 20
            if not next_cursor or next_cursor == cursor_score:
                break
            cursor_score = next_cursor
        logger.info("推荐流登记 {} 篇合格笔记(点赞 > {})", registered, cfg.min_note_likes)
        return registered

    def crawl(self) -> bool:
        """处理库内待爬笔记;返回 False 表示风控提前终止。"""
        pending = self._store.pending_notes()
        logger.info("待处理笔记 {} 篇", len(pending))
        for index, note in enumerate(pending, 1):
            note_id = note["note_id"]
            if index > 1:
                self._sleep()
            logger.info("[{}/{}] 笔记 {}", index, len(pending), note_id)
            try:
                self._process_note(note)
            except RiskControlError:
                self._store.set_note_status(note_id, "blocked", "461 风控")
                logger.warning("触发风控,本次运行提前结束(进度已保存);冷却后重跑 crawl 可断点续爬。")
                return False
            except Exception as error:
                logger.exception("笔记 {} 处理失败: {}", note_id, error)
                self._store.set_note_status(note_id, "error", str(error)[:500])
        logger.info("本轮爬取完成,运行 export 导出语料。")
        return True

    # ---- 单篇处理 ----

    def _process_note(self, note) -> None:
        note_id = note["note_id"]
        token = note["xsec_token"] or ""
        if not token:
            self._store.set_note_status(note_id, "error", "缺少 xsec_token")
            logger.warning("缺少 xsec_token,跳过")
            return
        if note["status"] != "detail_ok":
            if not self._fetch_detail(note_id, token):
                return
        self._crawl_comments(note_id, token)
        self._store.set_note_status(note_id, "done")

    def _fetch_detail(self, note_id: str, token: str) -> bool:
        note_url = (
            f"https://www.xiaohongshu.com/explore/{note_id}"
            f"?xsec_token={token}&xsec_source=pc_feed"
        )
        success, msg, res = self._apis.get_note_info(note_url)
        self._check_risk_control(success, res, msg)
        if not success:
            self._store.set_note_status(note_id, "error", str(msg)[:500])
            logger.warning("详情获取失败: {}", msg)
            return False
        items = ((res or {}).get("data") or {}).get("items") or []
        if not items:
            self._store.set_note_status(note_id, "error", "详情响应为空")
            return False
        card = items[0].get("note_card") or {}
        interact = card.get("interact_info") or {}
        liked = parse_likes(interact.get("liked_count"))
        if liked <= self._cfg.min_note_likes:
            self._store.set_note_status(note_id, "low_likes")
            logger.info("详情点赞 {} 未超过门槛 {},跳过", liked, self._cfg.min_note_likes)
            return False
        images = []
        for image in card.get("image_list") or []:
            info_list = image.get("info_list") or []
            if len(info_list) >= 2 and info_list[1].get("url"):
                images.append(info_list[1]["url"])
            elif image.get("url_default"):
                images.append(image["url_default"])
        streams = (((card.get("video") or {}).get("media") or {}).get("stream") or {}).get("h264") or []
        video_addr = ""
        if streams:
            video_addr = streams[0].get("master_url") or streams[0].get("url") or ""
        tags = [tag["name"] for tag in (card.get("tag_list") or [])
                if isinstance(tag, dict) and tag.get("name")]
        user = card.get("user") or {}
        title = (card.get("title") or "").strip() or "(无标题)"
        self._store.set_note_detail(
            note_id=note_id,
            title=title,
            note_desc=card.get("desc") or "",
            tags=json.dumps(tags, ensure_ascii=False),
            images=json.dumps(images, ensure_ascii=False),
            video=video_addr,
            liked_count=liked,
            collected_count=parse_likes(interact.get("collected_count")),
            comment_count=parse_likes(interact.get("comment_count")),
            share_count=parse_likes(interact.get("share_count")),
            user_id=user.get("user_id") or "",
            nickname=user.get("nickname") or "",
            note_type="视频" if card.get("type") == "video" else "图文",
            note_url=note_url,
        )
        logger.info("详情合格: {} (点赞 {})", title[:40], liked)
        return True

    def _crawl_comments(self, note_id: str, token: str) -> None:
        row = self._store.get_note(note_id)
        if row is None or row["comments_done"]:
            return
        cursor = row["comment_cursor"] or ""
        empty_streak = 0
        pages = 0
        while pages < self._cfg.max_comment_pages:
            self._sleep()
            success, msg, res = self._apis.get_note_out_comment(note_id, cursor, token)
            self._check_risk_control(success, res, msg)
            if not success:
                raise RuntimeError(f"评论接口失败: {msg}")
            data = (res or {}).get("data") or {}
            comments = data.get("comments") or []
            rows = []
            for comment in comments:
                comment_id = comment.get("id")
                if not comment_id:
                    continue
                user = comment.get("user_info") or {}
                rows.append((
                    str(comment_id),
                    note_id,
                    comment.get("content") or "",
                    parse_likes(comment.get("like_count")),
                    user.get("nickname") or "",
                    user.get("user_id") or "",
                    comment.get("ip_location") or "",
                    comment.get("create_time"),
                ))
            inserted = self._store.insert_comments(rows)
            pages += 1
            logger.info(
                "  评论第 {} 页:取到 {} 条,新增 {} 条,库内累计 {} 条",
                pages, len(rows), inserted, self._store.count_comments(note_id),
            )
            empty_streak = empty_streak + 1 if not rows else 0
            if empty_streak >= 2:
                break
            new_cursor = str(data.get("cursor") or "")
            if not data.get("has_more") or not new_cursor or new_cursor == cursor:
                break
            cursor = new_cursor
            self._store.set_comment_progress(note_id, cursor, 0)
        self._store.set_comment_progress(note_id, "", 1)
        if pages >= self._cfg.max_comment_pages:
            logger.warning("  达到最大评论页数上限,提前收尾")

    # ---- 内部 ----

    def _sleep(self) -> None:
        time.sleep(random.uniform(self._cfg.interval_min, self._cfg.interval_max))

    @staticmethod
    def _check_risk_control(success: bool, res, msg) -> None:
        if success:
            return
        code = (res or {}).get("code")
        if code == 461 or "461" in str(msg):
            raise RiskControlError(f"账号触发风控(461): {msg}")
