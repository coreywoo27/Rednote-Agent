"""评论接口响应解析与文本清洗。"""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass
class Comment:
    comment_id: str
    note_id: str
    parent_id: str | None  # None = 一级评论,否则为所属一级评论 id
    reply_to_comment_id: str | None  # 楼中楼里"回复某条评论"的目标;缺失时不能确认直接回复对象
    content: str
    user_id: str
    nickname: str
    ip_location: str
    like_count: int
    create_time: int  # 毫秒时间戳,缺失为 0
    raw: dict  # 原始 JSON,留作事后重新配对


def _s(obj: dict, key: str) -> str:
    value = obj.get(key)
    return value if isinstance(value, str) else ""


def _i(obj: dict, key: str) -> int:
    try:
        return int(obj.get(key) or 0)
    except (TypeError, ValueError):
        return 0


def _parse_user(c: dict) -> tuple[str, str]:
    user = c.get("user") if isinstance(c.get("user"), dict) else c.get("user_info")
    user = user if isinstance(user, dict) else {}
    user_id = _s(user, "user_id") or _s(c, "user_id")
    nickname = _s(user, "nickname") or _s(c, "nickname")
    return user_id, nickname


def parse_comment_obj(c: dict, note_id: str, parent_id: str | None) -> Comment | None:
    cid = _s(c, "id")
    if not cid:
        return None
    user_id, nickname = _parse_user(c)
    target = c.get("target_comment")
    target = target if isinstance(target, dict) else {}
    return Comment(
        comment_id=cid,
        note_id=note_id,
        parent_id=parent_id,
        reply_to_comment_id=_s(c, "reply_to_comment_id") or _s(target, "id") or None,
        content=_s(c, "content"),
        user_id=user_id,
        nickname=nickname,
        ip_location=_s(c, "ip_location"),
        like_count=_i(c, "like_count"),
        create_time=_i(c, "time") or _i(c, "create_time"),
        raw=c,
    )


def parse_comment_page(
    payload: dict, note_id: str
) -> tuple[list[Comment], list[Comment]]:
    """解析 /comment/page 响应 → (一级评论列表, 内联子回复预览)。"""
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    tops: list[Comment] = []
    inline_subs: list[Comment] = []
    for c in data.get("comments") or []:
        if not isinstance(c, dict):
            continue
        top = parse_comment_obj(c, note_id, None)
        if top is None:
            continue
        tops.append(top)
        for sc in c.get("sub_comments") or []:
            if isinstance(sc, dict):
                sub = parse_comment_obj(sc, note_id, top.comment_id)
                if sub:
                    inline_subs.append(sub)
    return tops, inline_subs


def parse_sub_page(payload: dict, note_id: str, root_id: str) -> list[Comment]:
    """解析 /comment/sub/page 响应 → 子回复列表。"""
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    out: list[Comment] = []
    for c in data.get("comments") or []:
        if isinstance(c, dict):
            sub = parse_comment_obj(c, note_id, root_id)
            if sub:
                out.append(sub)
    return out


def page_cursor(payload: dict) -> tuple[str, bool]:
    """返回 (下一页 cursor, has_more)。cursor 为空即视为翻页结束。"""
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    cursor = data.get("cursor")
    cursor = cursor if isinstance(cursor, str) else ""
    return cursor, bool(data.get("has_more"))


# 表情符号区间(含变体选择符、ZWJ、国旗),用于识别"纯表情评论"
_EMOJI_RE = re.compile(
    "["
    "\U0001F000-\U0001FAFF"
    "\U00002600-\U000027BF"
    "\U00002B00-\U00002BFF"
    "\U0001F1E6-\U0001F1FF"
    "\U0000FE00-\U0000FE0F"
    "\U0000200D"
    "]+",
    flags=re.UNICODE,
)


def clean_text(s: str) -> str:
    """规整文本:统一换行、压缩连续空白,保留原有换行结构。"""
    s = s.replace("\r", "\n")
    s = re.sub(r"[ \t　]+", " ", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()


def has_text_content(s: str) -> bool:
    """去掉表情与空白后是否还有文字/数字,用于过滤纯表情、纯标点评论。"""
    # Rednote serializes built-in emoji as text such as [笑哭R].
    s = re.sub(r"\[[^\[\]\n]{1,30}R\]", "", s)
    return bool(re.search(r"\w", _EMOJI_RE.sub("", s), flags=re.UNICODE))


def has_at_symbol(text: str) -> bool:
    """正文中的半角/全角 @ 均排除，不删除符号后继续使用。"""
    return "@" in text or "＠" in text


def is_direct_reply(root_id: str, reply_id: str, reply_to: str | None, raw: dict) -> bool:
    """必须有明确目标，且已知目标一致指向根评论。"""
    target = raw.get("target_comment")
    target = target if isinstance(target, dict) else {}
    targets = [value for value in (reply_to, _s(raw, "reply_to_comment_id"), _s(target, "id")) if value]
    return reply_id != root_id and bool(targets) and all(value == root_id for value in targets)
