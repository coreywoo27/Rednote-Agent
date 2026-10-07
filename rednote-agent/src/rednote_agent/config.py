from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Section(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SessionConfig(Section):
    max_notes: int = Field(default=10, ge=1, le=10000)
    max_comments: int = Field(default=3, ge=0, le=1000)
    max_errors: int = Field(default=3, ge=1)
    db_path: str = "data/agent.db"
    dry_run: bool = True


class DiscoveryConfig(Section):
    source: Literal["homefeed", "search"] = "homefeed"
    channel: str = "homefeed_recommend"
    query: str = ""
    max_pages: int = Field(default=3, ge=1, le=100)
    page_size: int = Field(default=20, ge=1, le=20)
    min_likes: int = Field(default=1000, ge=0)
    note_types: list[Literal["normal", "video"]] = ["normal"]
    include_keywords: list[str] = []
    exclude_keywords: list[str] = ["广告", "抽奖"]

    @model_validator(mode="after")
    def check_query(self):
        if self.source == "search" and not self.query.strip():
            raise ValueError("search requires a nonempty query")
        if any(not term.strip() for term in self.include_keywords + self.exclude_keywords):
            raise ValueError("keywords cannot be empty")
        return self


class RateConfig(Section):
    interval_min: float = Field(default=5, ge=0)
    interval_max: float = Field(default=10, ge=0)
    comment_interval_min: float = Field(default=30, ge=0)
    comment_interval_max: float = Field(default=60, ge=0)

    @model_validator(mode="after")
    def check_ranges(self):
        if self.interval_max < self.interval_min:
            raise ValueError("interval_max must be >= interval_min")
        if self.comment_interval_max < self.comment_interval_min:
            raise ValueError("comment_interval_max must be >= comment_interval_min")
        return self


class PlatformConfig(Section):
    read_comment_path: str = "../read_comment"
    login: Literal["cookie", "qrcode", "phone"] = "cookie"
    request_timeout: float = Field(default=30, gt=0)


class ModelConfig(Section):
    backend: Literal["openai", "huggingface"] = "openai"
    name: str = "Qwen/Qwen3-VL-4B-Instruct"
    api_base: str = "http://localhost:8000/v1"
    temperature: float = Field(default=0.7, ge=0, le=2)
    max_new_tokens: int = Field(default=256, ge=32, le=4096)
    timeout: float = Field(default=90, gt=0)
    max_images: int = Field(default=2, ge=0, le=8)
    max_text_chars: int = Field(default=6000, ge=1, le=100000)
    max_comment_chars: int = Field(default=200, ge=1, le=1000)
    min_confidence: float = Field(default=0.7, ge=0, le=1)
    device: Literal["auto", "cpu", "mps", "cuda"] = "auto"


class Config(Section):
    session: SessionConfig = Field(default_factory=SessionConfig)
    discovery: DiscoveryConfig = Field(default_factory=DiscoveryConfig)
    rate: RateConfig = Field(default_factory=RateConfig)
    platform: PlatformConfig = Field(default_factory=PlatformConfig)
    model: ModelConfig = Field(default_factory=ModelConfig)


def load_config(path: str | Path) -> Config:
    path = Path(path).expanduser().resolve()
    with path.open("rb") as handle:
        cfg = Config.model_validate(tomllib.load(handle))
    # All relative paths are based on the config file, independent of the CLI's cwd.
    cfg.session.db_path = str((path.parent / cfg.session.db_path).resolve())
    cfg.platform.read_comment_path = str((path.parent / cfg.platform.read_comment_path).resolve())
    return cfg
