"""笔记链接解析:完整链接 / xhslink 短链 / 裸 note_id。   

评论接口需要与笔记来源配套的 xsec_token(2025 年起强制),token 只能来自
获取笔记的原始链接,因此 notes.txt 应使用浏览器地址栏复制的完整链接
(rednote.com 国际版;分享短链 xhslink.com 仍可自动解析)。
"""

from __future__ import annotations

import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

NOTE_ID_RE = re.compile(r"^[0-9a-f]{24}$", re.IGNORECASE)
DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)


class BadNoteLink(ValueError):
    """无法识别或缺少必要参数的笔记链接。"""


@dataclass
class NoteRef:
    raw: str
    note_id: str | None = None
    xsec_token: str | None = None
    xsec_source: str | None = None
    short_url: str | None = None
    url: str | None = None  # 解析出的完整链接

    @property
    def needs_resolve(self) -> bool:
        return self.note_id is None and self.short_url is not None


def parse_note_line(line: str) -> NoteRef:
    text = line.strip()
    if text.startswith(("http://", "https://")):
        parts = urllib.parse.urlsplit(text)
        host = parts.netloc.lower()
        if host == "xhslink.com" or host.endswith(".xhslink.com"):
            return NoteRef(raw=text, short_url=text)
        m = re.search(r"/(?:explore|discovery/item)/([0-9a-f]{24})", parts.path, re.IGNORECASE)
        if not m:
            m = re.search(r"/user/profile/[0-9a-f]{24}/([0-9a-f]{24})", parts.path, re.IGNORECASE)
        if not m:
            raise BadNoteLink(f"无法从链接中识别 note_id: {text}")
        query = urllib.parse.parse_qs(parts.query)
        token = (query.get("xsec_token") or [None])[0]
        if not token:
            raise BadNoteLink(
                f"链接缺少 xsec_token 参数,评论接口无法使用。"
                f"请从浏览器打开该笔记后复制地址栏完整链接: {text}"
            )
        source = (query.get("xsec_source") or [None])[0] or "pc_search"
        return NoteRef(
            raw=text, note_id=m.group(1), xsec_token=token, xsec_source=source, url=text
        )
    if NOTE_ID_RE.match(text):
        raise BadNoteLink(
            f"{text} 是裸 note_id,缺少评论接口必需的 xsec_token。"
            "请在浏览器打开该笔记,复制地址栏完整链接(含 xsec_token 参数)。"
        )
    raise BadNoteLink(f"无法识别的笔记链接: {text}")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """只取 302 的 Location,不访问跳转目标页。"""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def resolve_note_ref(
    ref: NoteRef, timeout: float = 15.0, user_agent: str | None = None
) -> NoteRef:
    """解析 xhslink 短链,返回带 note_id/xsec_token 的新 NoteRef。"""
    if ref.note_id or not ref.short_url:
        return ref
    request = urllib.request.Request(
        ref.short_url, headers={"User-Agent": user_agent or DEFAULT_UA}
    )
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        try:
            resp = opener.open(request, timeout=timeout)
            location = resp.headers.get("Location")
        except urllib.error.HTTPError as e:
            location = e.headers.get("Location")
    except Exception as e:
        raise BadNoteLink(f"短链解析失败: {ref.short_url} ({e})") from e
    if not location:
        raise BadNoteLink(f"短链未返回跳转地址: {ref.short_url}")
    resolved = parse_note_line(urllib.parse.urljoin(ref.short_url, location))
    resolved.raw = ref.raw
    return resolved


def load_notes_file(path: str | Path) -> list[NoteRef]:
    """读取笔记列表文件,跳过空行与 # 注释;解析失败的行带行号报错。"""
    refs: list[NoteRef] = []
    for lineno, raw in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        try:
            refs.append(parse_note_line(line))
        except BadNoteLink as e:
            raise BadNoteLink(f"第 {lineno} 行: {e}") from e
    return refs
