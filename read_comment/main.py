# encoding: utf-8
"""RedNote-Codex-v2 命令行入口。

Spider_XHS 纯 API 签名层(无浏览器) + RedNote-Codex 语料流水线:
首页推荐流发现 → 帖子详情 → 一级评论,AI 质量筛选,导出 LoRA 训练对。

常用命令:
    python main.py validate
    python main.py crawl
    python main.py crawl --skip-discover
    python main.py filter
    python main.py export
"""

from __future__ import annotations

import argparse
import sys

from loguru import logger

from apis.xhs_pc_apis import XHS_Apis
from v2.config import load_ai_api_key, load_config, load_cookies
from v2.export import export_training_pairs
from v2.filter import AiFilter, load_prompt
from v2.pipeline import Pipeline, RiskControlError
from v2.store import Store
from xhs_utils.xhs_pc import XHSPcAuth


def _build_auth(login: str, cookies: str):
    if login == "qrcode":
        return XHSPcAuth.from_qrcode_login(show_in_terminal=True)
    if login == "phone":
        return XHSPcAuth.from_phone_login()
    if not cookies:
        logger.error("cookie 登录需要先在 .env 中填写 COOKIES(浏览器完整 Cookie 请求头)")
        return None
    return XHSPcAuth.from_cookie(cookies)


def _cmd_validate(args) -> int:
    auth = _build_auth(args.login, load_cookies())
    if auth is None:
        return 1
    try:
        try:
            apis = XHS_Apis(auth).bootstrap()
        except RuntimeError as error:
            logger.error("登录态校验失败(Cookie 可能失效): {}", error)
            return 1
        success, msg, res = apis.get_user_me()
        if not success:
            logger.error("user/me 失败: {}", msg)
            return 1
        data = (res or {}).get("data") or {}
        logger.info("登录态正常: nickname={} user_id={}", data.get("nickname"), data.get("user_id"))
        return 0
    finally:
        auth.close()


def _cmd_crawl(args) -> int:
    cfg = load_config(args.config)
    if args.feed_limit is not None:
        cfg.feed_limit = args.feed_limit
    auth = _build_auth(args.login, load_cookies())
    if auth is None:
        return 1
    try:
        try:
            apis = XHS_Apis(auth).bootstrap()
        except RuntimeError as error:
            logger.error("初始化失败(Cookie 可能失效或未登录): {}", error)
            return 1
        store = Store(cfg.db_path)
        pipeline = Pipeline(apis, store, cfg)
        try:
            if not args.skip_discover:
                pipeline.discover()
            ok = pipeline.crawl()
        except RiskControlError:
            logger.warning("触发风控(461),请冷却 5-10 分钟后重跑,进度已保存可断点续爬。")
            return 2
        return 0 if ok else 2
    finally:
        auth.close()


def _cmd_filter(args) -> int:
    cfg = load_config(args.config)
    api_key = load_ai_api_key()
    if not api_key:
        logger.error("AI 筛选需要在 .env 中填写 AI_API_KEY")
        return 1
    store = Store(cfg.db_path)
    prompt = load_prompt(cfg.ai_prompt_file)
    ai_filter = AiFilter(cfg.ai_api_base, api_key, cfg.ai_model, prompt, store, cfg)
    count = ai_filter.run(retry_failed=args.retry)
    return 0 if count >= 0 else 1


def _cmd_export(args) -> int:
    cfg = load_config(args.config)
    out_path = args.out or cfg.export_out
    store = Store(cfg.db_path)
    count = export_training_pairs(
        store, out_path, cfg.min_note_likes, cfg.min_comment_likes, cfg.top_k,
        note_context=not args.no_context,
    )
    logger.info("导出 {} 条训练对 → {}", count, out_path)
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="RedNote-Codex-v2",
        description="小红书首页推荐 + 高赞一级评论采集 + AI 质量筛选 + 训练对导出",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    crawl_parser = sub.add_parser("crawl", help="推荐流发现 + 详情 + 一级评论")
    crawl_parser.add_argument("--config", default="config.toml")
    crawl_parser.add_argument("--login", choices=["cookie", "qrcode", "phone"], default="cookie")
    crawl_parser.add_argument("--feed-limit", type=int, default=None, help="本轮登记合格帖子数上限")
    crawl_parser.add_argument("--skip-discover", action="store_true", help="跳过推荐流发现,只处理库内待爬笔记")
    crawl_parser.set_defaults(func=_cmd_crawl)

    filter_parser = sub.add_parser("filter", help="AI 质量筛选(有趣的评论)")
    filter_parser.add_argument("--config", default="config.toml")
    filter_parser.add_argument("--retry", action="store_true", help="重试上次 AI 筛选失败的笔记")
    filter_parser.set_defaults(func=_cmd_filter)

    export_parser = sub.add_parser("export", help="导出 LoRA 训练对 JSONL")
    export_parser.add_argument("--config", default="config.toml")
    export_parser.add_argument("--out", default=None, help="输出文件路径(默认取 config)")
    export_parser.add_argument("--no-context", action="store_true", help="不生成 帖子→评论 类型的训练对")
    export_parser.set_defaults(func=_cmd_export)

    validate_parser = sub.add_parser("validate", help="校验 Cookie 与登录态")
    validate_parser.add_argument("--login", choices=["cookie", "qrcode", "phone"], default="cookie")
    validate_parser.set_defaults(func=_cmd_validate)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
