"""命令行入口:python -m xhs_corpus {validate|crawl|export}"""

from __future__ import annotations

import argparse
import logging
import sqlite3
import sys
from pathlib import Path

from .browser import TransportError, XhsTransport
from .client import XhsApiError, XhsClient
from .config import Config, ConfigError
from .crawler import Crawler
from .export import export_corpus
from .links import BadNoteLink
from .store import Store

log = logging.getLogger("xhs_corpus")


def _add_config_arg(p: argparse.ArgumentParser) -> None:
    p.add_argument("--config", help="配置文件路径(默认当前目录 config.toml)")


def _add_cookie_arg(p: argparse.ArgumentParser) -> None:
    p.add_argument("--cookie", help="Cookie 字符串(优先于配置文件与环境变量 XHS_COOKIE)")


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="xhs_corpus", description="RedNote(rednote.com)评论 (comment+answer) 语料采集"
    )
    sub = ap.add_subparsers(dest="command", required=True)

    p = sub.add_parser("validate", help="校验 Cookie 与签名传输是否可用")
    _add_config_arg(p)
    _add_cookie_arg(p)

    p = sub.add_parser("crawl", help="抓取评论入库(可反复运行,自动断点续爬)")
    _add_config_arg(p)
    _add_cookie_arg(p)
    p.add_argument("--notes", help="笔记链接列表文件(默认取配置 notes_file)")
    p.add_argument("--db", help="SQLite 数据库路径(默认取配置 db_path)")

    p = sub.add_parser("export", help="从数据库导出 (comment, reply) 配对 JSONL")
    _add_config_arg(p)
    p.add_argument("--db", help="SQLite 数据库路径(默认取配置 db_path)")
    p.add_argument("--out", help="输出 JSONL 路径(默认取配置 export_out)")
    p.add_argument("--min-len", type=int, help="input/output 两侧最小字符数(默认取配置)")

    return ap


def _make_client(cfg: Config, transport: XhsTransport) -> XhsClient:
    return XhsClient(
        transport,
        interval_min=cfg.interval_min,
        interval_max=cfg.interval_max,
        max_retries=cfg.max_retries,
    )


def cmd_validate(args) -> int:
    cfg = Config.load(args.config)
    try:
        cookie = cfg.resolved_cookie(args.cookie)
    except ConfigError as e:
        log.error("%s", e)
        return 1
    transport = XhsTransport(cookie, headless=cfg.headless, transport=cfg.transport)
    client = _make_client(cfg, transport)
    log.info("启动浏览器并加载 Cookie(首次启动可能较慢)…")
    try:
        transport.start(timeout_s=cfg.request_timeout + 10)
    except Exception as e:
        log.error("浏览器启动失败: %s", e)
        return 1
    try:
        log.info("UA: %s", transport.user_agent)
        log.info("签名传输策略: %s", transport.strategy or "(尚未锁定,将自动探测)")
        try:
            payload = client.get_top_comments("000000000000000000000000", "", "pc_search", "")
            log.info("接口连通:code=%s(占位笔记无数据属正常)", payload.get("code"))
        except XhsApiError as e:
            log.info("接口连通:收到结构化响应 code=%s → 签名传输层可用", e.code)
            if str(e.code) == "461":
                log.warning("但当前账号处于风控状态,请等待 5-10 分钟后再 crawl。")
        log.info("验证通过:可运行 `python -m xhs_corpus crawl` 开始采集。")
        return 0
    except TransportError as e:
        log.error("传输失败: %s", e)
        return 1
    finally:
        transport.close()


def cmd_crawl(args) -> int:
    cfg = Config.load(args.config)
    try:
        cookie = cfg.resolved_cookie(args.cookie)
    except ConfigError as e:
        log.error("%s", e)
        return 1
    notes_file = args.notes or str(cfg.notes_file)
    db_path = args.db or str(cfg.db_path)
    if not Path(notes_file).exists():
        log.error("笔记列表文件不存在: %s(每行一个含 xsec_token 的完整笔记链接)", notes_file)
        return 1

    store = Store(db_path)
    transport = XhsTransport(cookie, headless=cfg.headless, transport=cfg.transport)
    client = _make_client(cfg, transport)
    crawler = Crawler(store, client, transport)
    try:
        transport.start(timeout_s=cfg.request_timeout + 10)
        log.info("签名传输策略: %s", transport.strategy or "auto")
        ok = crawler.run(notes_file)
        return 0 if ok else 1
    except KeyboardInterrupt:
        log.info("已手动中断;进度已保存,重新运行 crawl 即可续爬。")
        return 130
    except (ConfigError, BadNoteLink) as e:
        log.error("%s", e)
        return 1
    finally:
        transport.close()
        store.close()


def cmd_export(args) -> int:
    cfg = Config.load(args.config)
    db_path = args.db or str(cfg.db_path)
    out_path = args.out or str(cfg.export_out)
    min_len = args.min_len if args.min_len is not None else cfg.export_min_len
    if not Path(db_path).exists():
        log.error("数据库不存在: %s(请先运行 crawl)", db_path)
        return 1
    try:
        stats = export_corpus(db_path, out_path, min_len=min_len)
    except sqlite3.OperationalError as e:
        log.error("数据库读取失败(%s):请确认已运行 crawl", e)
        return 1
    log.info(
        "导出完成:%s\n  候选配对 %d → 写入 %d(纯表情/无文字 %d,过短 %d,重复 %d)",
        out_path, stats["pairs"], stats["written"],
        stats["no_text"], stats["too_short"], stats["duplicate"],
    )
    return 0


def main(argv=None) -> None:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S"
    )
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    args = build_parser().parse_args(argv)
    handlers = {"validate": cmd_validate, "crawl": cmd_crawl, "export": cmd_export}
    sys.exit(handlers[args.command](args))
