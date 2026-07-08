"""Event model-output contract schemas (design doc §9.3).

Used to validate model JSON output. The ``ModelEventOutput`` envelope is the
top-level contract a single video analysis must satisfy.
"""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


class EventRelation(BaseModel):
    relation_type: str
    target_event_ref: str | None = None


class ModelEvent(BaseModel):
    event_ref: str | None = None
    event_code: str
    start_time_ms: int
    key_moment_ms: int
    end_time_ms: int
    confidence: float = Field(..., ge=0, le=1)
    description: str = Field(..., min_length=1)
    replay: bool = False
    attributes: dict[str, Any] | None = None
    relations: list[EventRelation] = Field(default_factory=list)

    @field_validator("start_time_ms", "key_moment_ms", "end_time_ms")
    @classmethod
    def _int_ms(cls, v: int) -> int:
        if isinstance(v, bool):
            raise ValueError("must be int not bool")
        return int(v)


class ModelEventOutput(BaseModel):
    """Top-level model output envelope for a single video file."""
    video_filename: str = ""
    events: list[ModelEvent] = Field(default_factory=list)

    model_config = {"extra": "ignore"}
