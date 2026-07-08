"""Shared response/error schemas."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Generic, TypeVar

from pydantic import BaseModel, ConfigDict, model_validator

T = TypeVar("T")


class TZAwareModel(BaseModel):
    """Ensures all datetime fields are UTC-aware on output.

    SQLite's ``current_timestamp`` returns naive UTC datetimes; without
    this, JavaScript treats the serialized string as local time, breaking
    the ``Asia/Shanghai`` conversion in the frontend.
    """

    model_config = ConfigDict(from_attributes=True)

    @model_validator(mode="after")
    def _ensure_utc(self) -> "TZAwareModel":
        for name in type(self).model_fields:
            v = getattr(self, name, None)
            if isinstance(v, datetime) and v.tzinfo is None:
                setattr(self, name, v.replace(tzinfo=timezone.utc))
        return self


class ErrorResponse(BaseModel):
    code: str
    message: str
    details: Any | None = None


class PaginatedResponse(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int
    page_size: int
