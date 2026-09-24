"""Playwright 签名传输层(目标站点:rednote.com 国际版)。

在 rednote.com 页面的真实浏览器环境里发请求,让站点自己的签名体系为请求背书:
无需(也无法可靠地)在本地复刻签名算法,平台升级签名版本时只要站点自身可用,
本层即可继续工作。

三种策略按序自动探测,成功一次后锁定:
  fetch  — 页面上下文用 fetch 发请求(站点给 window.fetch 挂了签名拦截器时可用)
  xhr    — 页面上下文用 XMLHttpRequest 发请求(老式拦截器)
  manual — 调 window._webmsxyw 取 x-s/x-t 手工带头(无 x-s-common,兜底)

注意:rednote.com 前端实测并未给 window.fetch/XHR 挂签名拦截器(SPA 请求走
自己的封装并附带 x-s/x-t/x-s-common),因此 fetch/xhr 策略会被签名校验拒绝,
auto 探测最终落在 manual;manual 的签名键在 rednote.com 上是大写 X-s/X-t,
取值时对大小写不敏感。若 manual 仍被 406 拒绝,说明服务端还要求 x-s-common
或 Cookie(a1) 一致性,需用已登录 Cookie 实测确认。
"""

from __future__ import annotations

import json
import time

from .config import parse_cookie_keys

TRANSPORTS = ("fetch", "xhr", "manual")
_HOME = "https://www.rednote.com/"


class TransportError(RuntimeError):
    """传输层失败(网络、环境、全部策略被拒等)。"""


class NonJsonResponse(TransportError):
    """响应不是 JSON——通常意味着 Cookie 失效被重定向到登录页。"""

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


class SignatureRejected(TransportError):
    """签名被服务端拒绝(406/-1)。与网络类失败区分:重试无意义,应立即降级。"""


_JS_FETCH = """
async ([url]) => {
  try {
    const resp = await fetch(url, {
      credentials: 'include',
      headers: {'accept': 'application/json, text/plain, */*'},
    });
    return {status: resp.status, body: await resp.text()};
  } catch (e) {
    return {status: 0, body: 'fetch error: ' + e.message};
  }
}
"""

_JS_XHR = """
async ([url]) => {
  return await new Promise((resolve) => {
    try {
      const xhr = new XMLHttpRequest();
      xhr.open('GET', url, true);
      xhr.timeout = 20000;
      xhr.onload = () => resolve({status: xhr.status, body: xhr.responseText});
      xhr.ontimeout = () => resolve({status: 0, body: 'xhr timeout'});
      xhr.onerror = () => resolve({status: 0, body: 'xhr error'});
      xhr.send();
    } catch (e) {
      resolve({status: 0, body: 'xhr exception: ' + e.message});
    }
  });
}
"""

_JS_MANUAL = """
async ([url]) => {
  try {
    if (typeof window._webmsxyw !== 'function') {
      return {status: -2, body: 'window._webmsxyw 不可用'};
    }
    const ret = window._webmsxyw(url, undefined);
    const h = (ret && (ret.headers || ret)) || {};
    // 签名键大小写不敏感:国内版返回 x-s/x-t,rednote.com 返回大写 X-s/X-t
    const pick = (re) => {
      for (const k of Object.keys(h)) {
        if (re.test(k)) return h[k];
      }
      return '';
    };
    const xs = pick(/^x-s$/i) || h.xs || '';
    const xt = pick(/^x-t$/i) || h.xt || '';
    if (!xs) return {status: -2, body: '签名结果为空'};
    let trace = '';
    for (let i = 0; i < 32; i++) trace += '0123456789abcdef'[Math.floor(Math.random() * 16)];
    const resp = await fetch(url, {
      credentials: 'include',
      headers: {
        'accept': 'application/json, text/plain, */*',
        'x-s': String(xs),
        'x-t': String(xt),
        'x-b3-traceid': trace,
      },
    });
    return {status: resp.status, body: await resp.text()};
  } catch (e) {
    return {status: 0, body: 'manual error: ' + e.message};
  }
}
"""

_JS_BY_STRATEGY = {"fetch": _JS_FETCH, "xhr": _JS_XHR, "manual": _JS_MANUAL}


def parse_cookie_string(cookie_str: str) -> list[dict]:
    """Cookie 字符串 → Playwright add_cookies 所需的列表(作用于 rednote.com 域)。"""
    cookies = []
    for name, value in parse_cookie_keys(cookie_str).items():
        cookies.append(
            {"name": name, "value": value, "domain": ".rednote.com", "path": "/"}
        )
    return cookies


class XhsTransport:
    """浏览器常驻签名传输层,get_json(url) 返回解析后的 JSON dict。"""

    def __init__(
        self,
        cookie_str: str,
        headless: bool = True,
        transport: str = "auto",
        user_agent: str = "",
    ):
        self._cookie_str = cookie_str
        self._headless = headless
        self._strategy: str | None = None if transport == "auto" else transport
        self._user_agent = user_agent
        self._pw = self._browser = self._context = self._page = None
        self.user_agent = ""

    @property
    def strategy(self) -> str | None:
        return self._strategy

    @property
    def page(self):
        """常驻页面;供页面导航类采集(帖子详情/推荐流/harvest)复用。"""
        return self._page

    def start(self, timeout_s: float = 30.0) -> None:
        from playwright.sync_api import sync_playwright

        self._pw = sync_playwright().start()
        self._browser = self._pw.chromium.launch(
            headless=self._headless,
            args=["--disable-blink-features=AutomationControlled"],
            ignore_default_args=["--enable-automation"],
        )
        context_kwargs = {}
        if self._user_agent:
            context_kwargs["user_agent"] = self._user_agent
        self._context = self._browser.new_context(**context_kwargs)
        self._context.add_cookies(parse_cookie_string(self._cookie_str))
        self._page = self._context.new_page()
        self._page.add_init_script(
            "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"
        )
        self._page.goto(_HOME, wait_until="domcontentloaded", timeout=timeout_s * 1000)
        self.user_agent = self._page.evaluate("navigator.userAgent")
        deadline = time.time() + timeout_s
        while time.time() < deadline:
            if self._page.evaluate("typeof window._webmsxyw === 'function'"):
                break
            self._page.wait_for_timeout(500)
        # _webmsxyw 缺失不视为致命:fetch/xhr 拦截器策略不依赖它

    def close(self) -> None:
        for obj in (self._context, self._browser):
            try:
                if obj:
                    obj.close()
            except Exception:
                pass
        try:
            if self._pw:
                self._pw.stop()
        except Exception:
            pass

    # ---- 对外请求入口 ----

    def get_json(self, url: str) -> dict:
        if self._strategy:
            return self._via(self._strategy, url, detecting=False)
        errors = []
        signature_only = True
        for name in TRANSPORTS:
            try:
                data = self._via(name, url, detecting=True)
                self._strategy = name
                return data
            except TransportError as e:
                errors.append(f"{name}: {e}")
                if not isinstance(e, SignatureRejected):
                    signature_only = False
        message = (
            "所有传输策略均失败("
            + " | ".join(errors)
            + ")。可能原因:Cookie 未登录/失效,或站点前端结构变更。"
        )
        if signature_only:
            raise SignatureRejected(message)
        raise TransportError(message)

    def _via(self, strategy: str, url: str, detecting: bool) -> dict:
        raw = self._call(strategy, url)
        status = raw.get("status")
        body = raw.get("body")
        if isinstance(body, dict):
            data = body
        elif isinstance(body, str):
            text = body.strip()
            if not text.startswith("{"):
                if status == -2:
                    raise TransportError(f"{strategy}: {text}")
                raise NonJsonResponse(
                    f"{strategy}: 响应非 JSON(status={status},开头: {text[:80]!r})",
                    status=status,
                )
            try:
                data = json.loads(text)
            except ValueError as e:
                raise NonJsonResponse(
                    f"{strategy}: JSON 解析失败({e}),开头: {text[:80]!r}", status=status
                )
        else:
            raise TransportError(f"{strategy}: 未知响应类型 {type(body).__name__}")
        if not isinstance(data, dict):
            raise TransportError(f"{strategy}: 响应不是对象: {data!r}")
        if detecting:
            # 探测阶段:406/-1 说明该策略签名无效,换下一个
            code = data.get("code")
            if status == 406 or code == 406 or code == -1:
                raise SignatureRejected(f"{strategy}: 签名被拒(406/-1)")
        return data

    def _call(self, strategy: str, url: str) -> dict:
        result = None
        for attempt in (1, 2):
            try:
                result = self._page.evaluate(_JS_BY_STRATEGY[strategy], [url])
                break
            except Exception as e:  # SPA 跳转瞬间执行上下文被销毁等瞬态错误
                transient = any(
                    word in str(e).lower()
                    for word in ("context", "navigation", "closed", "crash")
                )
                if transient and attempt == 1:
                    self._page.wait_for_timeout(1500)
                    continue
                raise TransportError(f"{strategy}: 页面执行失败({e})") from e
        if not isinstance(result, dict) or "status" not in result:
            raise TransportError(f"{strategy}: 页面返回异常: {result!r}")
        return result
