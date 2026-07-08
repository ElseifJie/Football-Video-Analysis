"""Match schemas for upload, list, and detail endpoints."""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from app.schemas.common import TZAwareModel


class MatchVideoOut(TZAwareModel):
    id: str
    sequence: int
    filename: str
    original_filename: str
    object_key: str
    size_bytes: int
    format: str
    duration_ms: int | None = None
    created_at: datetime


class MatchSummary(TZAwareModel):
    id: str
    match_id: str
    bucket: str
    prefix: str
    video_count: int
    total_size_bytes: int
    status: str
    created_at: datetime
    active_task_ids: list[str] = Field(default_factory=list)


class MatchDetail(MatchSummary):
    videos: list[MatchVideoOut] = Field(default_factory=list)


class MatchListFilters(BaseModel):
    keyword: str | None = None
    page: int = 1
    page_size: int = 20


class AnalyzeMatchRequest(BaseModel):
    prompt_template_id: str | None = None
    preprocessing_mode: str = "token_budget"
    max_video_tokens: int | None = None
    min_frames: int | None = None
    fps: float | None = None
    model_ids: list[str] = Field(default_factory=list)


class BulkUploadResult(BaseModel):
    """Result of a multi-file upload. Each file becomes its own Match."""
    matches: list[MatchDetail]
    total: int = Field(default=0, description="Number of matches created")
