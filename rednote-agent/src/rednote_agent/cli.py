from __future__ import annotations

import argparse
import importlib.metadata
import json
import logging
import os
import shutil
import subprocess
import sys
from dataclasses import asdict
from importlib.resources import files
from pathlib import Path

from dotenv import load_dotenv

from .agent import Agent
from .config import load_config
from .models import DemoModel, HuggingFaceModel, OpenAIModel
from .platform import FixturePlatform, RedNotePlatform, load_legacy
from .schema import Note
from .store import Store


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(description="RedNote LangGraph agent")
    commands = root.add_subparsers(dest="command", required=True)
    for name in ("doctor", "validate", "run", "demo", "export"):
        command = commands.add_parser(name)
        command.add_argument("--config", default="config.toml")
        if name in ("run", "demo"):
            command.add_argument("--max-notes", type=int)
            command.add_argument("--max-comments", type=int)
            command.add_argument("--db", help="SQLite 路径，相对于当前目录")
        if name in ("validate", "run"):
            command.add_argument("--login", choices=["cookie", "qrcode", "phone"])
        if name == "run":
            command.add_argument("--publish", action="store_true", help="明确启用真实评论发布")
        if name == "demo":
            command.add_argument("--fixture", help="本地帖子 JSON 数组；始终使用示例模型")
        if name == "export":
            command.add_argument("--out", default="data/decisions.jsonl")
    return root


def doctor(cfg):
    result = {
        "python": sys.version.split()[0],
        "model_backend": cfg.model.backend,
        "model_name": cfg.model.name,
        "cookie_configured": bool(os.getenv("COOKIES", "").strip()),
        "api_key_configured": bool(os.getenv("AI_API_KEY", "").strip()),
    }
    interactive_login = (
        Path(cfg.platform.read_comment_path) / "apis/xhs_pc_login_apis.py"
    ).is_file()
    result["login_capabilities"] = {
        "cookie": True,
        "qrcode": interactive_login,
        "phone": interactive_login,
    }
    ok = True
    if cfg.platform.login != "cookie" and not interactive_login:
        ok = False
    for package in ("langgraph", "langchain-openai", "curl_cffi"):
        result[package] = importlib.metadata.version(package)
    if cfg.model.backend == "huggingface":
        for package in ("transformers", "torch", "accelerate"):
            try:
                result[package] = importlib.metadata.version(package)
            except importlib.metadata.PackageNotFoundError:
                result[package] = "missing: install .[hf]"
                ok = False
    node = shutil.which("node")
    if node:
        version = subprocess.check_output([node, "--version"], text=True).strip()
        result["node"] = version
        ok = ok and int(version.lstrip("v").split(".")[0]) >= 20
    else:
        result["node"] = "missing"
        ok = False
    try:
        load_legacy(cfg.platform.read_comment_path)
        result["read_comment"] = "import OK (no network request)"
    except Exception as error:
        result["read_comment"] = f"import failed: {type(error).__name__}"
        ok = False
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        cfg = load_config(args.config)
        load_dotenv(Path(args.config).resolve().parent / ".env")
        if getattr(args, "login", None):
            cfg.platform.login = args.login
        for key in ("max_notes", "max_comments"):
            value = getattr(args, key, None)
            if value is not None:
                setattr(cfg.session, key, value)
        # Revalidate CLI overrides using the same configuration constraints.
        cfg = type(cfg).model_validate(cfg.model_dump())
        if args.command == "doctor":
            return doctor(cfg)
        if args.command == "validate":
            platform = RedNotePlatform(cfg, os.getenv("COOKIES", "").strip())
            try:
                platform.login()
                print("登录态校验成功")
            finally:
                platform.close()
            return 0
        if args.command == "export":
            store = Store(cfg.session.db_path)
            try:
                print(store.export(args.out))
            finally:
                store.close()
            return 0
        if args.command == "demo":
            cfg.session.dry_run = True
            raw = (
                Path(args.fixture).read_text(encoding="utf-8")
                if args.fixture
                else (
                    files("rednote_agent")
                    .joinpath("fixtures/demo.json")
                    .read_text(encoding="utf-8")
                )
            )
            notes = [
                Note(
                    **{
                        **row,
                        "images": tuple(row.get("images", [])),
                        "tags": tuple(row.get("tags", [])),
                    }
                )
                for row in json.loads(raw)
            ]
            platform, model = FixturePlatform(notes), DemoModel()
            cfg.session.db_path = str(Path(cfg.session.db_path).with_name("demo.db"))
        else:
            if not cfg.session.dry_run and not args.publish:
                raise ValueError("真实发布必须显式指定 --publish；或将 dry_run 改回 true")
            cfg.session.dry_run = not args.publish
            platform = RedNotePlatform(cfg, os.getenv("COOKIES", "").strip())
            if cfg.model.backend == "huggingface":
                model = HuggingFaceModel(cfg.model)
            else:
                key = os.getenv("AI_API_KEY", "").strip()
                if not key:
                    raise ValueError("请填写 AI_API_KEY；本地模型服务可填 local")
                model = OpenAIModel(cfg.model, key, os.getenv("AI_API_BASE") or None)
        if args.db:
            cfg.session.db_path = str(Path(args.db).expanduser().resolve())
        store = Store(cfg.session.db_path)
        try:
            summary = Agent(cfg, platform, model, store).run()
            print(json.dumps(asdict(summary), ensure_ascii=False, indent=2))
            return {"completed": 0, "interrupted": 130, "blocked": 2, "uncertain": 3}.get(
                summary.status, 1
            )
        finally:
            store.close()
    except ValueError as error:
        # Configuration errors can be shown; remote API/auth exception payloads cannot.
        print(f"配置错误: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    except Exception as error:
        print(f"执行失败: {type(error).__name__}（检查 doctor 和配置）", file=sys.stderr)
        return 1
