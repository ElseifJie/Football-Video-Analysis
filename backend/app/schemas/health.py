"""Health check schemas (design doc §11.4)."""
from __future__ import annotations

from pydantic import BaseModel


class LiveResponse(BaseModel):
    status: str = "ok"


class ReadyResponse(BaseModel):
    status: str
    database: str
    redis: str
