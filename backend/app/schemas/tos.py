"""TOS preview schemas (design doc §11.1)."""
from __future__ import annotations

from pydantic import BaseModel, Field


class TosPreviewRequest(BaseModel):
    tos_uri: str = Field(..., description="tos://bucket/prefix/")


class PreviewFile(BaseModel):
    sequence: int
    filename: str
    uri: str
    size_bytes: int
    format: str  # mp4 / avi


class TosPreviewResponse(BaseModel):
    match_id: str | None = None
    valid: bool
    files: list[PreviewFile] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
