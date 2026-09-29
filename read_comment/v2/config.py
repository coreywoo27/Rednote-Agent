# encoding: utf-8
"""配置加载:config.toml 提供阈值与限速,.env 提供 COOKIES 和 AI_API_KEY。"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


@dataclass
class CrawlConfig:
    min_note_likes: int = 1000
    min_comment_likes: int = 1000
    top_k: int = 5
    feed_limit: int = 20
    feed_channel: str = "homefeed_recommend"
    max_comment_pages: int = 100
    interval_min: float = 2.0
    interval_max: float = 5.0
    db_path: str = "data/v2.db"
    export_out: str = "data/corpus.jsonl"
    ai_api_base: str = "https://api.deepseek.com/v1"
    ai_model: str = "deepseek-chat"
    ai_prompt_file: str = "prompt.md"
    ai_interval_min: float = 1.0
    ai_interval_max: float = 3.0

    def __post_init__(self) -> None:
        if self.interval_max < self.interval_min:
            self.interval_max = self.interval_min
        if self.ai_interval_max < self.ai_interval_min:
            self.ai_interval_max = self.ai_interval_min


def load_config(path: str = "config.toml") -> CrawlConfig:
    config_path = Path(path)
    data = {}
    if config_path.is_file():
        with open(config_path, "rb") as handle:
            data = tomllib.load(handle)
    known = set(CrawlConfig.__dataclass_fields__)
    return CrawlConfig(**{key: value for key, value in data.items() if key in known})


def load_cookies(env_file: str = ".env") -> str:
    load_dotenv(env_file)
    return os.getenv("COOKIES", "").strip()


def load_ai_api_key(env_file: str = ".env") -> str:
    load_dotenv(env_file)
    return os.getenv("AI_API_KEY", "").strip()
