from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal
from urllib.parse import urlencode

from pydantic import BaseModel, ConfigDict, Field, model_validator


@dataclass(frozen=True)
class Candidate:
    note_id: str
    token: str = field(default="", repr=False)
    title: str = ""
    likes: int = 0
    note_type: str = "normal"
    source: str = "pc_feed"

    @property
    def url(self) -> str:
        return f"https://www.xiaohongshu.com/explore/{self.note_id}?" + urlencode(
            {"xsec_token": self.token, "xsec_source": self.source}
        )


@dataclass(frozen=True)
class Note:
    note_id: str
    title: str
    text: str
    likes: int = 0
    note_type: str = "normal"
    tags: tuple[str, ...] = ()
    images: tuple[str, ...] = ()


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    action: Literal["comment", "exit"]
    reason: str = Field(min_length=1, max_length=500)
    confidence: float = Field(ge=0, le=1)
    comment: str = Field(default="", max_length=2000)

    @model_validator(mode="after")
    def check_comment(self):
        self.comment = self.comment.strip()
        if self.action == "comment" and not self.comment:
            raise ValueError("comment action requires nonempty text")
        if self.action == "exit" and self.comment:
            raise ValueError("exit action cannot include a comment")
        return self


class PlatformError(RuntimeError):
    pass


class RiskControlError(PlatformError):
    pass


class AuthenticationError(PlatformError):
    pass


class PublishUncertainError(PlatformError):
    """A write may have succeeded; never retry it automatically."""
