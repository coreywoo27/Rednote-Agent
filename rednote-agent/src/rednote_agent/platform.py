"""Reuse read_comment in place, without copying or modifying its signature code."""

from __future__ import annotations

import importlib
import random
import re
import shutil
import sys
import time
from collections.abc import Iterator
from pathlib import Path

from .config import Config
from .policy import accepts
from .schema import (
    AuthenticationError,
    Candidate,
    Note,
    PlatformError,
    PublishUncertainError,
    RiskControlError,
)


def parse_likes(value) -> int:
    text = str(value or "0").strip().replace(",", "").rstrip("+")
    match = re.fullmatch(r"(\d+(?:\.\d+)?)\s*([万亿wWkK]?)", text)
    if not match:
        return 0
    factor = {"万": 10000, "亿": 100000000, "w": 10000, "k": 1000}
    return int(float(match[1]) * factor.get(match[2].lower(), 1))


def check_result(success, message, response) -> dict:
    response = response if isinstance(response, dict) else {}
    code = str(response.get("code", ""))
    message = str(message or "")
    if code in {"461", "429", "-3000"} or any(
        term in message.lower() for term in ("461", "captcha", "验证码", "风控", "频繁")
    ):
        raise RiskControlError("平台触发风控或限流；本轮停止")
    if code in {"401", "403", "-100", "-101"} or "未登录" in message:
        raise AuthenticationError("登录态失效或访问被拒绝")
    if not success:
        # Don't expose remote errors containing signing payloads or credentials.
        raise PlatformError(f"平台请求失败（code={code or 'unknown'}）")
    return response.get("data") or {}


def load_legacy(path: str):
    root = Path(path).resolve()
    for required in ("apis/xhs_pc_apis.py", "xhs_utils/xhs_pc/auth.py"):
        if not (root / required).is_file():
            raise ValueError(f"read_comment 缺少文件: {root / required}")
    if not shutil.which("node"):
        raise ValueError("read_comment 签名需要 Node.js 20+")
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    api_module = importlib.import_module("apis.xhs_pc_apis")
    auth_module = importlib.import_module("xhs_utils.xhs_pc")
    for module in (api_module, auth_module):
        if not Path(module.__file__).resolve().is_relative_to(root):
            raise ValueError("已加载的模块与 read_comment_path 冲突；请使用独立进程")
    return api_module.XHS_Apis, auth_module.XHSPcAuth


class GuardedTransport:
    """Inspect status before legacy APIs swallow non-JSON HTTP failures."""

    def __init__(self, inner):
        self.inner = inner
        self.last_error = None
        self.closed = False

    def __getattr__(self, name):
        return getattr(self.inner, name)

    def request(self, method, url, **kwargs):
        if self.last_error is not None:
            raise self.last_error
        response = self.inner.request(method, url, **kwargs)
        if response.status_code in (401, 403, 429, 461):
            error_type = (
                AuthenticationError if response.status_code in (401, 403) else (RiskControlError)
            )
            self.last_error = error_type(f"HTTP {response.status_code}: 本轮停止")
            raise self.last_error
        return response

    def get(self, url, **kwargs):
        return self.request("GET", url, **kwargs)

    def post(self, url, **kwargs):
        return self.request("POST", url, **kwargs)

    def put(self, url, **kwargs):
        return self.request("PUT", url, **kwargs)

    def close(self):
        if not self.closed:
            self.inner.close()
            self.closed = True


class RedNotePlatform:
    def __init__(self, cfg: Config, cookies: str = ""):
        self.cfg = cfg
        self.cookies = cookies
        self.auth = None
        self.apis = None
        self.transport = None
        self.scope = ""

    def login(self):
        apis_class, auth_class = load_legacy(self.cfg.platform.read_comment_path)
        from xhs_utils.xhs_pc.http import PcHttpClient

        login = self.cfg.platform.login
        if (
            login != "cookie"
            and not (
                Path(self.cfg.platform.read_comment_path) / "apis/xhs_pc_login_apis.py"
            ).is_file()
        ):
            raise ValueError(
                "当前 read_comment 缺少 apis/xhs_pc_login_apis.py，扫码/短信登录不可用；"
                "请使用 Cookie 登录，或补齐原项目的登录模块"
            )
        if login == "cookie" and not self.cookies:
            raise AuthenticationError("请在 .env 中填写 COOKIES，或使用 --login qrcode")
        # Own the transport before invoking a factory: cookie bootstrap may fail before return.
        self.transport = GuardedTransport(PcHttpClient())
        try:
            if login == "cookie":
                self.auth = auth_class.from_cookie(self.cookies, http_client=self.transport)
            elif login == "qrcode":
                self.auth = auth_class.from_qrcode_login(
                    show_in_terminal=True, http_client=self.transport
                )
            else:
                self.auth = auth_class.from_phone_login(http_client=self.transport)
        except Exception:
            if self.transport.last_error is not None:
                raise self.transport.last_error from None
            raise
        self.apis = apis_class(self.auth)
        self.scope = "xhs:" + self.auth.user_id
        self.cookies = ""

    def pause(self, *, comment: bool = False):
        rate = self.cfg.rate
        low, high = (
            (rate.comment_interval_min, rate.comment_interval_max)
            if comment
            else (rate.interval_min, rate.interval_max)
        )
        time.sleep(random.uniform(low, high))

    def _data(self, result):
        if self.transport is not None and self.transport.last_error is not None:
            raise self.transport.last_error
        return check_result(*result)

    def discover(self) -> Iterator[Candidate]:
        cfg = self.cfg.discovery
        cursor, seen, search_id = "", set(), None
        if cfg.source == "search":
            from xhs_utils.xhs_pc.params import generate_search_id

            search_id = generate_search_id()
        for page in range(cfg.max_pages):
            self.pause()
            if cfg.source == "search":
                result = self.apis.search_note(cfg.query, page=page + 1, search_id=search_id)
            else:
                result = self.apis.get_homefeed_recommend(
                    cfg.channel,
                    cursor,
                    1 if page == 0 else 3,
                    page * cfg.page_size,
                    num=cfg.page_size,
                    need_num=min(10, cfg.page_size),
                )
            data = self._data(result)
            items = data.get("items") or []
            if not items:
                break
            for item in items:
                if item.get("model_type") not in (None, "note"):
                    continue
                card = item.get("note_card") or {}
                note_id = card.get("note_id") or item.get("id")
                if not note_id or note_id in seen:
                    continue
                seen.add(note_id)
                candidate = Candidate(
                    note_id=str(note_id),
                    token=item.get("xsec_token") or "",
                    title=card.get("display_title") or card.get("title") or "",
                    likes=parse_likes((card.get("interact_info") or {}).get("liked_count")),
                    note_type=card.get("type") or "normal",
                    source="pc_search" if cfg.source == "search" else "pc_feed",
                )
                if candidate.token and accepts(candidate, cfg):
                    yield candidate
            if cfg.source == "search":
                if not data.get("has_more"):
                    break
            else:
                next_cursor = str(data.get("cursor_score") or "")
                if not next_cursor or next_cursor == cursor:
                    break
                cursor = next_cursor

    def read(self, candidate: Candidate) -> Note:
        self.pause()
        data = self._data(self.apis.get_note_info(candidate.url))
        for item in data.get("items") or []:
            card = item.get("note_card") or {}
            actual_id = item.get("id") or card.get("note_id")
            if actual_id != candidate.note_id:
                continue
            images = []
            for image in card.get("image_list") or []:
                url = image.get("url_default")
                if not url:
                    infos = image.get("info_list") or []
                    url = next((info.get("url") for info in infos if info.get("url")), None)
                if url:
                    images.append(url)
            return Note(
                note_id=candidate.note_id,
                title=card.get("title") or "",
                text=card.get("desc") or "",
                likes=parse_likes((card.get("interact_info") or {}).get("liked_count")),
                note_type=card.get("type") or "normal",
                tags=tuple(tag["name"] for tag in card.get("tag_list") or [] if tag.get("name")),
                images=tuple(images),
            )
        raise PlatformError("详情为空或返回的 note_id 与请求不匹配")

    def publish(self, note: Note, comment: str) -> str:
        if self.cfg.session.dry_run:
            raise PlatformError("dry_run 禁止真实发布")
        self.pause(comment=True)
        api = "/api/sns/web/v1/comment/post"
        payload = {"note_id": note.note_id, "content": comment, "at_users": []}
        headers, cookies, body = self.apis._request_params(api, payload, "POST")
        try:
            response = self.apis.http.post(
                self.apis.base_url + api,
                headers=headers,
                cookies=cookies,
                data=body,
                timeout=self.cfg.platform.request_timeout,
            )
            if response.status_code in (401, 403, 429, 461):
                check_result(False, "", {"code": response.status_code})
            if response.status_code >= 500:
                raise PublishUncertainError("发布服务异常；请人工核实，不自动重试")
            result = response.json()
        except (RiskControlError, AuthenticationError):
            raise
        except Exception as error:
            raise PublishUncertainError("发布响应不明确；请人工核实，不自动重试") from error
        if not isinstance(result, dict) or not isinstance(result.get("success"), bool):
            raise PublishUncertainError("发布响应格式不明确；请人工核实，不自动重试")
        data = check_result(result["success"], result.get("msg"), result)
        if not isinstance(data, dict) or not isinstance(data.get("comment", {}), dict):
            raise PublishUncertainError("发布数据格式不明确；请人工核实，不自动重试")
        comment_id = (data.get("comment") or {}).get("id") or data.get("comment_id")
        if not comment_id:
            raise PublishUncertainError("平台未返回 comment_id；请人工核实，不自动重试")
        return str(comment_id)

    def close(self):
        try:
            if self.auth:
                self.auth.close()
            elif self.transport:
                self.transport.close()
        finally:
            self.apis = None
            self.auth = None
            self.transport = None
            self.cookies = ""


class FixturePlatform:
    """Offline fixture source: cannot publish to the platform."""

    def __init__(self, notes: list[Note]):
        self.notes = {note.note_id: note for note in notes}
        self.scope = "fixture"
        self.closed = False

    def login(self):
        pass

    def discover(self):
        for note in self.notes.values():
            yield Candidate(
                note.note_id, title=note.title, likes=note.likes, note_type=note.note_type
            )

    def read(self, candidate):
        return self.notes[candidate.note_id]

    def publish(self, note, comment):
        raise PlatformError("离线样例禁止发布")

    def close(self):
        self.closed = True
