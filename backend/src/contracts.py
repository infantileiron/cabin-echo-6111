from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_validator


class Login(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(min_length=3, max_length=150)
    password: str = Field(min_length=1, max_length=128)


class StartRun(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dataset_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    options: dict[str, JsonValue] = Field(default_factory=dict, max_length=20)


class ReviewInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    decision: Literal["approved", "returned"]
    note: str = Field(min_length=3, max_length=500)


class InspectionEventInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    event_id: str = Field(min_length=1, max_length=80)
    fan_id: str = Field(min_length=1, max_length=150)
    kind: Literal["inspection", "review"]
    verdict: Literal["fault", "ok"]
    inspector: str = Field(min_length=1, max_length=150)
    submitted_at: datetime
    note: str | None = Field(default=None, max_length=500)

    @field_validator("submitted_at")
    @classmethod
    def _require_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("submitted_at 必须带时区（ISO 8601，例如 2026-12-05T09:00:00Z）")
        return value


class InspectionBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    events: list[InspectionEventInput] = Field(min_length=1, max_length=100)
