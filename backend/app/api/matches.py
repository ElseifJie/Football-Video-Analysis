"""Match endpoints: upload, list, detail, delete, analyze."""
from __future__ import annotations

import os
from typing import Any

from fastapi import APIRouter, Depends, File, Query, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import db_session, idempotency_key
from app.core.config import settings
from app.core.errors import AppError, ErrorCode
from app.models.analysis_task import AnalysisTask
from app.models.enums import TASK_TERMINAL_STATES
from app.schemas.common import PaginatedResponse
from app.schemas.match import (
    AnalyzeMatchRequest,
    MatchDetail,
    MatchListFilters,
    MatchSummary,
)
from app.schemas.task import CreateTaskRequest, PreprocessingConfig, TaskSummary
from app.schemas.upload_job import UploadAcceptedResponse, UploadJobStatus
from app.services.match_service import (
    delete_match,
    get_match,
    list_matches,
    tos_uri_for_match,
)
from app.services.task_service import create_task, enqueue_task
from app.services.tos.preview import preview_directory
from app.services.upload_job import create_upload_job, get_upload_job

router = APIRouter(prefix="/matches", tags=["matches"])


@router.post("/upload", response_model=UploadAcceptedResponse, status_code=202)
def upload_videos(
    files: list[UploadFile] = File(..., description="一个或多个视频文件，每个文件会成为独立的比赛"),
) -> Any:
    """Upload video files. Each file becomes its own Match in its own TOS
    subfolder. Match ID is auto-derived from the video filename (no manual
    input needed). Files over 1.8GB are split into segments named
    ``{filename}_part_NNN.mp4`` under ``matches/{filename}/``.

    Returns immediately with an ``upload_id`` after saving files to disk.
    Server-side processing (FFmpeg split + TOS upload + DB write) runs
    asynchronously in a Celery worker. Poll GET /matches/uploads/{upload_id}
    for progress.
    """
    from app.services.upload_service import validate_video_format
    from app.core.errors import UploadTooLargeError

    if len(files) > settings.upload_max_file_count:
        raise UploadTooLargeError(
            f"too many files: maximum is {settings.upload_max_file_count}",
            details={"max_file_count": settings.upload_max_file_count},
        )

    # Save uploaded files to a durable temp dir (Celery worker will clean up).
    # Using transcode_tmp_dir so the path is consistent across API + worker.
    upload_id = _new_upload_id()
    temp_dir = os.path.join(settings.transcode_tmp_dir, upload_id)
    os.makedirs(temp_dir, exist_ok=True)

    temp_files: list[tuple[str, str, int]] = []
    total_written = 0
    try:
        for upload in files:
            if not upload.filename:
                continue
            validate_video_format(upload.filename)
            safe_name = os.path.basename(upload.filename)
            temp_path = os.path.join(temp_dir, f"{len(temp_files)}_{safe_name}")
            file_written = 0
            with open(temp_path, "wb") as f:
                while True:
                    chunk = upload.file.read(1024 * 1024)  # 1MB chunks
                    if not chunk:
                        break
                    file_written += len(chunk)
                    total_written += len(chunk)
                    if file_written > settings.upload_max_file_size_bytes:
                        raise UploadTooLargeError(
                            f"file {safe_name} exceeds the upload size limit",
                            details={"max_file_size_bytes": settings.upload_max_file_size_bytes},
                        )
                    if total_written > settings.upload_max_total_size_bytes:
                        raise UploadTooLargeError(
                            "upload batch exceeds the total size limit",
                            details={"max_total_size_bytes": settings.upload_max_total_size_bytes},
                        )
                    f.write(chunk)
            size = os.path.getsize(temp_path)
            temp_files.append((upload.filename, temp_path, size))

        if not temp_files:
            from app.core.errors import UploadFailedError
            raise UploadFailedError("no valid files uploaded")

        # Create Redis job record BEFORE enqueuing — the frontend will poll
        # this as soon as it receives the 202 response.
        file_meta = [{"name": f[0], "size": f[2]} for f in temp_files]
        job_id = create_upload_job(file_meta)

        # Enqueue Celery task for Phase B (server-side processing).
        from app.tasks.upload_task import process_upload_job
        process_upload_job.delay(job_id, temp_dir, temp_files)

        return UploadAcceptedResponse(upload_id=job_id, status="QUEUED")
    except Exception:
        # On failure, clean up temp files (Celery task hasn't started yet).
        import shutil
        shutil.rmtree(temp_dir, ignore_errors=True)
        raise


@router.get("/uploads/{upload_id}", response_model=UploadJobStatus)
def get_upload_status(upload_id: str) -> Any:
    """Poll upload job progress. Returns the current status, phase, progress
    percentage, and ETA from Redis. Returns 404 if the job is not found
    (expired TTL or never existed).
    """
    job = get_upload_job(upload_id)
    if not job:
        raise AppError(
            "upload job not found or expired",
            code="NOT_FOUND",
            http_status=404,
        )
    return job


def _new_upload_id() -> str:
    import uuid
    return uuid.uuid4().hex


@router.get("", response_model=PaginatedResponse[MatchSummary])
def get_matches(
    keyword: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(db_session),
) -> Any:
    filters = MatchListFilters(keyword=keyword, page=page, page_size=page_size)
    items, total = list_matches(db, filters)
    summaries = [MatchSummary.model_validate(m) for m in items]

    # Attach active (non-terminal) task ids for each match.
    match_ids = {s.match_id for s in summaries if s.match_id}
    if match_ids:
        terminal = [s.value for s in TASK_TERMINAL_STATES]
        active_tasks = db.scalars(
            select(AnalysisTask).where(
                AnalysisTask.match_id.in_(match_ids),
                ~AnalysisTask.status.in_(terminal),
            )
        ).all()
        active_map: dict[str, list[str]] = {}
        for t in active_tasks:
            active_map.setdefault(t.match_id, []).append(t.id)
        for s in summaries:
            s.active_task_ids = active_map.get(s.match_id, [])

    return PaginatedResponse[MatchSummary](
        items=summaries, total=total, page=page, page_size=page_size
    )


@router.get("/{match_id}", response_model=MatchDetail)
def get_match_detail(match_id: str, db: Session = Depends(db_session)) -> Any:
    match = get_match(db, match_id)
    _ = match.videos
    return match


@router.delete("/{match_id}", status_code=204, response_model=None)
def remove_match(match_id: str, db: Session = Depends(db_session)) -> None:
    match = get_match(db, match_id)
    terminal = [s.value for s in TASK_TERMINAL_STATES]
    active_task_id = db.scalar(
        select(AnalysisTask.id).where(
            AnalysisTask.match_id == match.match_id,
            ~AnalysisTask.status.in_(terminal),
        ).limit(1)
    )
    if active_task_id:
        raise AppError(
            f"比赛 {match.match_id} 仍有分析任务运行中",
            code=ErrorCode.MATCH_HAS_ACTIVE_TASKS,
            http_status=409,
            details={"task_id": active_task_id},
        )
    delete_match(db, match)
    db.commit()


@router.post("/{match_id}/analyze", response_model=list[TaskSummary], status_code=202)
def analyze_match(
    match_id: str,
    body: AnalyzeMatchRequest,
    db: Session = Depends(db_session),
    idem_key: str | None = Depends(idempotency_key),
) -> Any:
    """Start analysis for a match, creating one independent task per selected model.

    All tasks are created atomically and enqueued in parallel. While any task
    for this match is non-terminal, further analyze requests are rejected (409),
    which enforces one-batch-at-a-time concurrency control.
    """
    from app.core.config import settings

    match = get_match(db, match_id)

    # Validate model selection.
    if not body.model_ids:
        raise AppError("至少选择一个模型", code="NO_MODEL_SELECTED", http_status=400)
    allowed = {opt["id"] for opt in settings.model_options}
    unknown = [m for m in body.model_ids if m not in allowed]
    if unknown:
        raise AppError(
            f"未知模型: {', '.join(unknown)}",
            code="UNKNOWN_MODEL",
            http_status=400,
        )

    # Guard: reject if a non-terminal task already exists for this match.
    terminal = [s.value for s in TASK_TERMINAL_STATES]
    active = db.scalars(
        select(AnalysisTask).where(
            AnalysisTask.match_id == match.match_id,
            ~AnalysisTask.status.in_(terminal),
        ).limit(1)
    ).first()
    if active:
        raise AppError(
            f"比赛 {match.match_id} 已有分析任务进行中 (任务 {active.id[:8]})",
            code="TASK_ALREADY_RUNNING",
            http_status=409,
        )

    tos_uri = tos_uri_for_match(match)
    preview = preview_directory(tos_uri)
    if not preview.valid:
        from app.core.errors import InvalidVideoFilenameError
        raise InvalidVideoFilenameError("; ".join(preview.errors) or "invalid directory")

    # Build preprocessing config (shared across all models in this batch).
    preprocessing = PreprocessingConfig(
        mode=body.preprocessing_mode,
        max_video_tokens=body.max_video_tokens,
        min_frames=body.min_frames,
        fps=body.fps,
    )
    files = list(preview.files)

    # Create one task per model with a derived idempotency key per model.
    pairs: list[tuple[Any, bool]] = []
    for m in body.model_ids:
        request = CreateTaskRequest(
            tos_uri=tos_uri,
            prompt_template_id=body.prompt_template_id,
            preprocessing=preprocessing,
            model_id=m,
        )
        per_key = f"{idem_key}::{m}" if idem_key else None
        pairs.append(create_task(db, request, files, idempotency_key=per_key))

    db.commit()
    for task, created in pairs:
        if created:
            enqueue_task(task.id)
    return [task for task, _ in pairs]
