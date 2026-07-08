"""Task schemas (design doc §11.2, §13)."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.models.enums import FileStatus, TaskStatus
from app.schemas.common import TZAwareModel


class PreprocessingConfig(BaseModel):
    mode: Literal["token_budget", "fps"] = "token_budget"
    max_video_tokens: int | None = None
    min_frames: int | None = None
    fps: float | None = None


class CreateTaskRequest(BaseModel):
    tos_uri: str
    prompt_template_id: str | None = None
    preprocessing: PreprocessingConfig = Field(default_factory=PreprocessingConfig)
    model_id: str | None = None


class TaskVideoOut(TZAwareModel):
    id: str
    sequence: int
    filename: str
    source_uri: str
    format: str
    size_bytes: int
    duration_ms: int | None = None
    derived_uri: str | None = None
    ark_file_id: str | None = None
    status: FileStatus
    progress: int
    attempt_count: int
    error_code: str | None = None
    error_message: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None


class TaskSummary(TZAwareModel):
    id: str
    tos_uri: str
    match_id: str | None = None
    status: TaskStatus
    progress: int
    total_files: int
    completed_files: int
    failed_files: int
    model_id: str
    event_rule_version: str
    preprocess_mode: str
    prompt_name_snapshot: str | None = None
    prompt_version_snapshot: int | None = None
    cancel_requested: bool = False
    error_code: str | None = None
    error_message: str | None = None
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None


class TaskDetail(TaskSummary):
    idempotency_key: str | None = None
    preprocess_config: dict[str, Any] | None = None
    videos: list[TaskVideoOut] = Field(default_factory=list)


class OccurrenceOut(BaseModel):
    video_sequence: int
    video_filename: str
    event_id: str
    event_ref: str | None = None
    start_time_ms: int
    key_moment_ms: int
    end_time_ms: int
    start_time: str
    key_moment: str
    end_time: str
    confidence: float
    description: str
    attributes: dict[str, Any] | None = None
    relations: list[dict[str, Any]] = Field(default_factory=list)


class SummaryRow(BaseModel):
    priority: str
    event_code: str
    name_zh: str
    count: int
    occurrences: list[OccurrenceOut] = Field(default_factory=list)


class TaskResultsResponse(BaseModel):
    task_id: str
    match_id: str | None = None
    status: TaskStatus
    event_rule_version: str
    completed_files: int
    total_files: int
    failed_files: int
    summary: list[SummaryRow]
    errors: list[dict[str, Any]] = Field(default_factory=list)


class VideoRawOutput(BaseModel):
    video_id: str
    sequence: int
    filename: str
    raw_output: str | None = None


class TaskRawOutputResponse(BaseModel):
    task_id: str
    match_id: str | None = None
    videos: list[VideoRawOutput]


class TaskListFilters(BaseModel):
    status: TaskStatus | None = None
    keyword: str | None = None
    page: int = 1
    page_size: int = 20


class ExportPayload(BaseModel):
    """JSON export document (design doc §13)."""
    schema_version: str = "1.0"
    task: dict[str, Any]
    videos: list[dict[str, Any]]
    summary: list[dict[str, Any]]
    errors: list[dict[str, Any]] = Field(default_factory=list)
