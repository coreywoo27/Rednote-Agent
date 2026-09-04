"""配置加载与 Cookie 读取。"""

from __future__ import annotations

import os
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

if sys.version_info < (3, 11):  # pragma: no cover
    import tomli as tomllib  # type: ignore[no-redef]

# Cookie 里必须存在的键,缺失说明复制不完整
REQUIRED_COOKIE_KEYS = ("web_session", "a1")


class ConfigError(Exception):
    """配置或 Cookie 不完整。"""


@dataclass
class Config:
    cookie_file: Path = Path("data/cookie.txt")
    notes_file: Path = Path("data/notes.txt")
    db_path: Path = Path("data/xhs.db")
    export_out: Path = Path("data/corpus.jsonl")
    headless: bool = True
    transport: str = "auto"  # auto | fetch | xhr | manual
    interval_min: float = 2.0
    interval_max: float = 5.0
    request_timeout: float = 20.0
    max_retries: int = 3
    export_min_len: int = 2

    @classmethod
    def load(cls, path: str | os.PathLike | None = None) -> "Config":
        """从 TOML 加载;文件不存在时(未显式指定路径)用默认值。"""
        cfg = cls()
        file = Path(path) if path else Path("config.toml")
        if not file.exists():
            if path:
                raise ConfigError(f"配置文件不存在: {path}")
            return cfg
        data = tomllib.loads(file.read_text(encoding="utf-8"))
        for key in (
            "cookie_file", "notes_file", "db_path", "export_out",
            "headless", "transport", "interval_min", "interval_max",
            "request_timeout", "max_retries", "export_min_len",
        ):
            if key not in data:
                continue
            value = data[key]
            if key in ("cookie_file", "notes_file", "db_path", "export_out"):
                value = Path(value)
            if key == "transport" and value not in ("auto", "fetch", "xhr", "manual"):
                raise ConfigError(f"transport 配置非法: {value!r}")
            setattr(cfg, key, value)
        return cfg

    def resolved_cookie(self, override: str | None = None) -> str:
        """按 命令行参数 > 环境变量 > 配置文件 的顺序取 Cookie 并校验关键字段。"""
        if override:
            cookie = override
        elif os.environ.get("XHS_COOKIE"):
            cookie = os.environ["XHS_COOKIE"]
        elif Path(self.cookie_file).exists():
            cookie = Path(self.cookie_file).read_text(encoding="utf-8")
        else:
            raise ConfigError(
                f"未找到 Cookie:请将浏览器复制的 Cookie 字符串写入 {self.cookie_file},"
                "或设置环境变量 XHS_COOKIE,或用 --cookie 传入。"
            )
        cookie = cookie.strip()
        if cookie.lower().startswith("cookie:"):
            cookie = cookie[len("cookie:"):].strip()
        keys = parse_cookie_keys(cookie)
        missing = [k for k in REQUIRED_COOKIE_KEYS if k not in keys]
        if missing:
            raise ConfigError(
                f"Cookie 缺少关键字段: {', '.join(missing)}。"
                "请在登录 rednote.com 后,从开发者工具 Network 面板任一请求的请求头里完整复制 Cookie。"
            )
        return cookie


def parse_cookie_keys(cookie_str: str) -> dict[str, str]:
    """把 'k=v; k2=v2' 形式的 Cookie 字符串解析成 dict(仅用于校验/注入)。"""
    out: dict[str, str] = {}
    for part in cookie_str.replace("\n", ";").split(";"):
        part = part.strip()
        if not part or "=" not in part:
            continue
        k, _, v = part.partition("=")
        k = k.strip()
        if k:
            out[k] = v.strip()
    return out
