"""帖子详情提取:导航笔记页,解析 window.__INITIAL_STATE__,DOM 兜底。

rednote.com 的笔记页路由是 /discovery/item/<note_id>,页面水合前的
__INITIAL_STATE__ 携带 title/desc/tagList/imageList/interactInfo 等。
字段路径以国内版结构为先验,按防御式顺序尝试;全部失败时退回 DOM
选择器(og:title、正文节点、内容区图片),保证详情尽可能不空手而归。
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field

from .parser import clean_text

NOTE_URL = "https://www.rednote.com/discovery/item/{note_id}"


def note_page_url(note_id: str, xsec_token: str = "", xsec_source: str = "pc_feed") -> str:
    """笔记页完整 URL;缺 xsec_token 时站点报 300031(当前笔记暂时无法浏览)。"""
    url = NOTE_URL.format(note_id=note_id)
    if not xsec_token:
        return url
    from urllib.parse import urlencode

    return f"{url}?{urlencode({'xsec_token': xsec_token, 'xsec_source': xsec_source})}"

# 站点 CDN 图片 URL 的识别特征(用于 DOM 兜底时排除头像/图标)
_IMG_HOST_RE = re.compile(r"xhscdn|xiaohongshu|rednote", re.IGNORECASE)
_IMG_NOISE_RE = re.compile(r"avatar|logo|icon|favicon", re.IGNORECASE)
_EXT_RE = re.compile(r"\.(jpe?g|png|webp|gif)(?:[?!]|$)", re.IGNORECASE)


@dataclass
class NoteMeta:
    note_id: str
    title: str = ""
    desc: str = ""
    tags: list = field(default_factory=list)
    image_urls: list = field(default_factory=list)
    like_count: int = 0
    note_time: int = 0  # 发布时间(毫秒时间戳;解析不到为 0)
    source: str = ""  # "state" | "dom"

    @property
    def has_content(self) -> bool:
        return bool(self.title or self.desc or self.image_urls)


def parse_count_text(value) -> int:
    """'1.2万'/'3.4亿'/'1.5k'/'2,300'/数字 → int;解析失败返回 0。

    rednote/国内版都存在把计数渲染成中文(或英文 K/M)缩写的情况,
    interactInfo.likedCount 是字符串时必须换算成整数再入库。
    """
    if isinstance(value, bool):
        return 0
    if isinstance(value, (int, float)):
        return int(value)
    if not isinstance(value, str):
        return 0
    text = value.strip().replace(",", "")
    if not text:
        return 0
    # 长后缀在前,避免"千万"被"万"抢先截断
    for suffix, mult in (
        ("千万", 10_000_000), ("百万", 1_000_000), ("亿", 100_000_000),
        ("万", 10_000), ("k", 1_000), ("K", 1_000), ("m", 1_000_000),
        ("M", 1_000_000), ("b", 1_000_000_000), ("B", 1_000_000_000),
    ):
        if text.endswith(suffix):
            try:
                return int(float(text[: -len(suffix)].strip()) * mult)
            except ValueError:
                return 0
    try:
        return int(float(text))
    except ValueError:
        return 0


def _first_str(d: dict, *keys: str) -> str:
    """按优先级取第一个非空字符串值。"""
    for key in keys:
        value = d.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _image_url(entry) -> str:
    """从 imageList 单元格取最佳 URL:urlDefault → url → urlPre → infoList。"""
    if not isinstance(entry, dict):
        return ""
    url = _first_str(entry, "urlDefault", "url", "urlPre", "original")
    if url:
        return _https(url)
    info_list = entry.get("infoList") or entry.get("info_list")
    if isinstance(info_list, list):
        for info in info_list:
            if isinstance(info, dict):
                url = _first_str(info, "url")
                if url:
                    return _https(url)
    return ""


def _https(url: str) -> str:
    if url.startswith("//"):
        return "https:" + url
    if url.startswith("http://"):
        return "https://" + url[len("http://"):]
    return url


def _note_like_dict(obj, note_id: str) -> dict | None:
    """在 noteDetailMap 的一个条目里找到笔记正文 dict。"""
    if not isinstance(obj, dict):
        return None
    for candidate in (obj.get("note"), (obj.get("noteCard") or {}).get("note") if isinstance(obj.get("noteCard"), dict) else None):
        if isinstance(candidate, dict) and (candidate.get("desc") or candidate.get("imageList")):
            return candidate
    return None


def _scan_for_note(obj, depth: int = 0) -> dict | None:
    """兜底深扫:找第一个同时带 imageList 列表和 desc/title 的 dict。"""
    if depth > 8:
        return None
    if isinstance(obj, dict):
        if isinstance(obj.get("imageList"), list) and (obj.get("desc") or obj.get("title")):
            return obj
        for value in obj.values():
            found = _scan_for_note(value, depth + 1)
            if found:
                return found
    elif isinstance(obj, list):
        for value in obj[:50]:
            found = _scan_for_note(value, depth + 1)
            if found:
                return found
    return None


def parse_note_meta(state, note_id: str) -> NoteMeta | None:
    """从页面状态 dict 提取笔记详情;结构不符返回 None(交 DOM 兜底)。"""
    if not isinstance(state, dict):
        return None
    note = None
    branch = state.get("note")
    if isinstance(branch, dict):
        detail_map = branch.get("noteDetailMap") or branch.get("note_detail_map")
        if isinstance(detail_map, dict):
            entry = detail_map.get(note_id)
            if entry is None and detail_map:
                entry = next(iter(detail_map.values()))
            note = _note_like_dict(entry, note_id)
    if note is None:
        note = _scan_for_note(state)
    if note is None:
        return None

    tags: list[str] = []
    tag_list = note.get("tagList") or note.get("tag_list")
    if isinstance(tag_list, list):
        for tag in tag_list:
            if isinstance(tag, dict):
                name = _first_str(tag, "name", "title")
                if name:
                    tags.append(name)
            elif isinstance(tag, str) and tag.strip():
                tags.append(tag.strip())

    images: list[str] = []
    image_list = note.get("imageList") or note.get("image_list")
    if isinstance(image_list, list):
        for entry in image_list:
            url = _image_url(entry)
            if url and url not in images:
                images.append(url)

    interact = note.get("interactInfo") or note.get("interact_info")
    like_count = 0
    if isinstance(interact, dict):
        like_count = parse_count_text(interact.get("likedCount") or interact.get("liked_count"))

    meta = NoteMeta(
        note_id=note_id,
        title=clean_text(_first_str(note, "title")),
        desc=clean_text(_first_str(note, "desc", "description")),
        tags=tags,
        image_urls=images,
        like_count=like_count,
        note_time=int(note.get("time") or 0) if isinstance(note.get("time"), (int, float)) else 0,
        source="state",
    )
    return meta if meta.has_content else None


# ---- 页面提取(依赖 transport 的常驻页) ----

_JS_STATE = """
() => {
  const s = window.__INITIAL_STATE__;
  if (!s || typeof s !== 'object') return null;
  const snap = (o) => { try { return JSON.parse(JSON.stringify(o)); } catch (e) { return null; } };
  const full = snap(s);
  if (full) return full;
  const noteBranch = s.note ? snap(s.note) : null;
  return noteBranch ? { note: noteBranch } : null;
}
"""

_JS_DOM = """
() => {
  const out = {title: '', desc: '', images: []};
  const og = document.querySelector('meta[property="og:title"]') ||
             document.querySelector('meta[name="description"]');
  if (og) out.title = og.getAttribute('content') || '';
  const desc = document.querySelector('#detail-desc') ||
               document.querySelector('.note-text') ||
               document.querySelector('[class*="desc"]');
  if (desc) out.desc = desc.innerText || '';
  document.querySelectorAll('img').forEach((img) => {
    const src = img.currentSrc || img.src || '';
    if (src && /xhscdn|xiaohongshu|rednote/.test(src) && !/avatar|logo|icon|favicon/.test(src)) {
      out.images.push(src);
    }
  });
  return out;
}
"""


def extract_note_meta(
    transport,
    note_id: str,
    timeout_s: float = 20.0,
    xsec_token: str = "",
    xsec_source: str = "pc_feed",
) -> NoteMeta | None:
    """导航到笔记页并等待状态就绪,返回 NoteMeta;失败时 DOM 兜底,仍无则 None。

    复用传输层的常驻页(同一 SPA 路由,_webmsxyw 在导航后依然可用)。
    必须携带 xsec_token,否则站点返回 300031 并弹登录。
    """
    page = transport.page
    if page is None:
        return None
    url = note_page_url(note_id, xsec_token, xsec_source)
    try:
        page.goto(url, wait_until="domcontentloaded", timeout=timeout_s * 1000)
    except Exception:
        pass  # goto 超时不致命:状态可能已注入
    deadline = time.time() + timeout_s
    meta = None
    while time.time() < deadline:
        try:
            state = page.evaluate(_JS_STATE)
        except Exception:
            state = None
        meta = parse_note_meta(state, note_id)
        if meta:
            return meta
        page.wait_for_timeout(500)
    # 状态解析失败 → DOM 兜底
    try:
        dom = page.evaluate(_JS_DOM)
    except Exception:
        return meta  # None 或不完整的 state 解析结果
    if not isinstance(dom, dict):
        return meta
    images: list[str] = []
    for url in dom.get("images") or []:
        if isinstance(url, str) and _IMG_HOST_RE.search(url) and not _IMG_NOISE_RE.search(url):
            url = _https(url)
            if url not in images:
                images.append(url)
    dom_meta = NoteMeta(
        note_id=note_id,
        title=clean_text(dom.get("title") or ""),
        desc=clean_text(dom.get("desc") or ""),
        image_urls=images,
        source="dom",
    )
    return dom_meta if dom_meta.has_content else meta


# ---- 推荐流卡片解析(发现帖子用) ----


@dataclass
class FeedCard:
    note_id: str
    xsec_token: str = ""
    display_title: str = ""
    like_count: int = 0  # 卡片上的点赞数;0 可能表示字段缺失(未知)


def _feed_card_from(d: dict) -> FeedCard | None:
    """从一个含 xsec_token 的 dict 里取出 note_id + token + 点赞数。"""
    token = d.get("xsec_token") or d.get("xsecToken") or ""
    if not isinstance(token, str) or not token:
        return None
    card = d.get("note_card") if isinstance(d.get("note_card"), dict) else None
    if card is None and isinstance(d.get("noteCard"), dict):
        card = d["noteCard"]
    note_id = _first_str(d, "id", "noteId")
    if not note_id and card:
        note_id = _first_str(card, "noteId", "id")
    if not note_id:
        return None
    title = _first_str(card or {}, "display_title", "displayTitle", "title")
    like_count = 0
    interact = None
    for src in (card or {}, d):
        for key in ("interactInfo", "interact_info"):
            value = src.get(key)
            if isinstance(value, dict):
                interact = value
                break
        if interact is not None:
            break
    if interact is not None:
        like_count = parse_count_text(
            interact.get("likedCount") or interact.get("liked_count")
        )
    return FeedCard(
        note_id=note_id, xsec_token=token,
        display_title=clean_text(title), like_count=like_count,
    )


def parse_feed_cards(payload) -> list[FeedCard]:
    """从 homefeed 响应或页面状态中提取帖子卡片(防御式深扫,按出现顺序去重)。"""
    cards: list[FeedCard] = []
    seen: set[str] = set()

    def walk(obj, depth: int = 0) -> None:
        if depth > 8 or len(cards) > 200:
            return
        if isinstance(obj, dict):
            card = _feed_card_from(obj)
            if card and card.note_id not in seen:
                seen.add(card.note_id)
                cards.append(card)
            for value in obj.values():
                walk(value, depth + 1)
        elif isinstance(obj, list):
            for value in obj[:100]:
                walk(value, depth + 1)

    walk(payload)
    return cards
