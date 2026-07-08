"""Schema for upload job status polling (design: §upload-progress-persistence)."""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from app.schemas.common import TZAwareModel


class UploadFileProgress(BaseModel):
    name: str
    size: int
    status: str
    progress: int


class UploadJobStatus(TZAwareModel):
    """Status response for GET /api/v1/matches/uploads/{upload_id}.

    Mirrors the Redis hash in upload_job.py. All fields are strings in Redis;
    deserialization to typed Python happens in upload_job._deserialize.
    """

    upload_id: str
    status: str  # QUEUED | PROCESSING | SUCCEEDED | FAILED
    phase: str   # VALIDATING | SPLITTING | TOS_UPLOADING | DB_WRITING | DONE
    progress: int
    total_files: int
    completed_files: int
    failed_files: int
    total_size_bytes: int
    started_at: datetime | None = None
    updated_at: datetime | None = None
    eta_seconds: int | None = None
    error_code: str | None = None
    error_message: str | None = None
    files: list[UploadFileProgress] = Field(default_factory=list)
    match_ids: list[str] = Field(default_factory=list)


class UploadAcceptedResponse(BaseModel):
    """Response for POST /api/v1/matches/upload (HTTP 202).

    Returned immediately after files are saved to disk and a Celery task
    is enqueued. The frontend polls GET /uploads/{upload_id} for progress.
    """

    upload_id: str
    status: str = "QUEUED"
