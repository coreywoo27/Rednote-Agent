"""评论接口封装:限速、重试、错误码映射。"""

from __future__ import annotations

import random
import time
import urllib.parse

from .browser import NonJsonResponse, SignatureRejected, TransportError

BASE = "https://webapi.rednote.com"
COMMENT_PAGE = "/api/sns/web/v2/comment/page"
SUB_PAGE = "/api/sns/web/v2/comment/sub/page"


class XhsApiError(Exception):
    """接口层错误;code 为 RedNote 返回码。"""

    def __init__(self, message: str, code: int | str | None = None):
        super().__init__(message)
        self.code = code


class RiskControlError(XhsApiError):
    """461:账号触发风控。不要重试,冷却后从断点续爬。"""


class SignatureError(XhsApiError):
    """406 / -1:签名或环境校验失败。"""


class CookieExpiredError(XhsApiError):
    """响应被重定向到登录页等,Cookie 失效。"""


class XhsClient:
    def __init__(
        self,
        transport,
        interval_min: float = 2.0,
        interval_max: float = 5.0,
        max_retries: int = 3,
    ):
        self._transport = transport
        self._interval_min = interval_min
        self._interval_max = max(interval_min, interval_max)
        self._max_retries = max_retries

    def get_top_comments(
        self, note_id: str, xsec_token: str, xsec_source: str = "pc_search", cursor: str = ""
    ) -> dict:
        params = {
            "note_id": note_id,
            "cursor": cursor,
            "top_comment_id": "",
            "image_formats": "jpg,webp,avif",
            "xsec_token": xsec_token or "",
            "xsec_source": xsec_source or "pc_search",
        }
        return self._get(COMMENT_PAGE, params)

    def get_sub_comments(
        self, note_id: str, root_comment_id: str, xsec_token: str = "", cursor: str = ""
    ) -> dict:
        params = {
            "note_id": note_id,
            "root_comment_id": root_comment_id,
            "num": "10",
            "cursor": cursor,
            "top_comment_id": "",
            "image_formats": "jpg,webp,avif",
            "xsec_token": xsec_token or "",
            "xsec_source": "pc_search",
        }
        return self._get(SUB_PAGE, params)

    # ---- 内部 ----

    def _get(self, path: str, params: dict) -> dict:
        url = f"{BASE}{path}?{urllib.parse.urlencode(params)}"
        attempts = 0
        while True:
            self._throttle()
            attempts += 1
            try:
                payload = self._transport.get_json(url)
            except NonJsonResponse as e:
                raise CookieExpiredError(
                    f"响应非 JSON,Cookie 可能已失效或被拦截: {e}"
                ) from e
            except SignatureRejected as e:
                # 签名被拒不重试(重试必然同样被拒),交给调用方降级 harvest
                raise SignatureError(f"签名校验失败(服务端 406/-1): {e}") from e
            except TransportError as e:
                if attempts <= self._max_retries:
                    backoff = min(30.0, 2.0 ** attempts) + random.uniform(0, 1)
                    time.sleep(backoff)
                    continue
                raise XhsApiError(f"请求失败(已重试 {attempts - 1} 次): {e}") from e
            return self._check(payload)

    def _throttle(self) -> None:
        time.sleep(random.uniform(self._interval_min, self._interval_max))

    @staticmethod
    def _check(payload: dict) -> dict:
        code = payload.get("code")
        if code == 0 or payload.get("success") is True:
            return payload
        msg = payload.get("msg") or ""
        if code == 461:
            raise RiskControlError(
                f"账号触发风控(461){(':' + msg) if msg else ''}。"
                "请等待 5-10 分钟后再运行(支持断点续爬),期间请勿高频重试。",
                code,
            )
        if code == 406:
            raise SignatureError(
                f"签名校验失败(406){(':' + msg) if msg else ''}。"
                "多为浏览器环境与 Cookie 的 a1/UA 不一致,可运行 validate 复查。",
                code,
            )
        if code == -1:
            raise SignatureError(f"签名失败(code=-1): {msg}", code)
        raise XhsApiError(f"接口错误 code={code}: {msg}", code)
