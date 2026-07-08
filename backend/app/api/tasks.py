"""Task endpoints (design doc §11.2)."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session, selectinload

from app.api.deps import db_session, idempotency_key
from app.models.analysis_task import AnalysisTask
from app.models.enums import FileStatus, TaskStatus
from app.models.task_video import TaskVideo
from app.schemas.common import PaginatedResponse
from app.schemas.task import (
    CreateTaskRequest,
    TaskDetail,
    TaskListFilters,
    TaskRawOutputResponse,
    TaskResultsResponse,
    TaskSummary,
    VideoRawOutput,
)
from app.services.summary import build_summary
from app.services.task_service import (
    build_export,
    collect_failed_files,
    create_task,
    delete_task,
    enqueue_task,
    get_task,
    list_tasks,
    request_cancel,
    recalc_task_progress,
    reset_file_for_retry,
)
from app.services.tos.preview import preview_directory

router = APIRouter(prefix="/tasks", tags=["tasks"])


@router.post("", response_model=TaskSummary, status_code=202)
def post_create_task(
    body: CreateTaskRequest,
    db: Session = Depends(db_session),
    idem_key: str | None = Depends(idempotency_key),
) -> Any:
    """Create a task: server-side re-preview, persist snapshot, enqueue worker."""
    # Re-preview on the server (do not trust the front-end file list).
    preview = preview_directory(body.tos_uri)
    if not preview.valid:
        from app.core.errors import InvalidVideoFilenameError

        raise InvalidVideoFilenameError("; ".join(preview.errors) or "invalid directory")

    task, created = create_task(db, body, list(preview.files), idempotency_key=idem_key)
    db.commit()
    if created:
        enqueue_task(task.id)
    return task


@router.get("", response_model=PaginatedResponse[TaskSummary])
def get_tasks(
    status: TaskStatus | None = Query(default=None),
    keyword: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(db_session),
) -> Any:
    filters = TaskListFilters(status=status, keyword=keyword, page=page, page_size=page_size)
    items, total = list_tasks(db, filters)
    return PaginatedResponse[TaskSummary](
        items=items, total=total, page=page, page_size=page_size
    )


@router.get("/{task_id}", response_model=TaskDetail)
def get_task_detail(task_id: str, db: Session = Depends(db_session)) -> Any:
    task = get_task(db, task_id)
    # Eager-load videos.
    _ = task.videos
    return task


@router.get("/{task_id}/results", response_model=TaskResultsResponse)
def get_results(task_id: str, db: Session = Depends(db_session)) -> Any:
    task = get_task(db, task_id)
    summary = build_summary(db, task)
    return {
        "task_id": task.id,
        "match_id": task.match_id,
        "status": task.status,
        "event_rule_version": task.event_rule_version,
        "completed_files": task.completed_files,
        "total_files": task.total_files,
        "failed_files": task.failed_files,
        "summary": [r.model_dump() for r in summary],
        "errors": [],
    }


@router.post("/{task_id}/cancel", response_model=TaskSummary)
def cancel_task(task_id: str, db: Session = Depends(db_session)) -> Any:
    task = get_task(db, task_id)
    request_cancel(db, task)
    db.commit()
    return task


@router.post("/{task_id}/retry", response_model=TaskDetail)
def retry_failed(task_id: str, db: Session = Depends(db_session)) -> Any:
    task = get_task(db, task_id)
    retryable_statuses = {
        TaskStatus.FAILED.value,
        TaskStatus.PARTIAL_FAILED.value,
        TaskStatus.CANCELLED.value,
    }
    if task.status not in retryable_statuses:
        from app.core.errors import AppError, ErrorCode

        raise AppError(
            "only failed, partially failed, or cancelled tasks can be retried",
            code=ErrorCode.TASK_NOT_RETRYABLE,
            http_status=409,
        )

    videos_to_retry = list(collect_failed_files(db, task))
    if task.status == TaskStatus.CANCELLED.value:
        videos_to_retry.extend(
            video for video in task.videos
            if video.status == FileStatus.CANCELLED.value
        )
    for video in videos_to_retry:
        reset_file_for_retry(video)

    if not videos_to_retry:
        from app.core.errors import AppError, ErrorCode

        raise AppError(
            "task has no failed or cancelled files to retry",
            code=ErrorCode.TASK_NOT_RETRYABLE,
            http_status=409,
        )

    task.status = TaskStatus.PENDING.value
    task.cancel_requested = False
    task.started_at = None
    task.finished_at = None
    task.error_code = None
    task.error_message = None
    recalc_task_progress(db, task)
    db.commit()
    enqueue_task(task.id)
    _ = task.videos
    return task


@router.get("/{task_id}/export")
def export_task(task_id: str, db: Session = Depends(db_session)) -> JSONResponse:
    task = get_task(db, task_id)
    payload = build_export(db, task)
    filename = f"{task.match_id or task.id}_events.json"
    return JSONResponse(
        content=payload,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.delete("/{task_id}", status_code=204, response_model=None)
def remove_task(task_id: str, db: Session = Depends(db_session)) -> None:
    task = get_task(db, task_id)
    if task.status not in {status.value for status in (
        TaskStatus.SUCCEEDED,
        TaskStatus.PARTIAL_FAILED,
        TaskStatus.FAILED,
        TaskStatus.CANCELLED,
    )}:
        from app.core.errors import AppError, ErrorCode

        raise AppError(
            "running tasks cannot be deleted; cancel the task and wait for completion first",
            code=ErrorCode.TASK_STILL_RUNNING,
            http_status=409,
        )
    delete_task(db, task)
    db.commit()


@router.get("/{task_id}/raw-output", response_model=TaskRawOutputResponse)
def get_task_raw_output(task_id: str, db: Session = Depends(db_session)) -> Any:
    from sqlalchemy import select
    task = db.scalars(
        select(AnalysisTask)
        .where(AnalysisTask.id == task_id)
        .options(
            selectinload(AnalysisTask.videos).selectinload(TaskVideo.attempts)
        )
    ).first()
    if task is None:
        from app.core.errors import TaskNotFoundError
        raise TaskNotFoundError(f"task {task_id} not found")
    videos_output: list[VideoRawOutput] = []
    for video in task.videos:
        raw_output = None
        latest_infer = None
        for attempt in video.attempts:
            if attempt.stage == "INFER" and attempt.status == "SUCCEEDED":
                if latest_infer is None or attempt.attempt_no > latest_infer.attempt_no:
                    latest_infer = attempt
        if latest_infer and latest_infer.raw_response:
            raw_output = latest_infer.raw_response
        videos_output.append(
            VideoRawOutput(
                video_id=video.id,
                sequence=video.sequence,
                filename=video.filename,
                raw_output=raw_output,
            )
        )
    return TaskRawOutputResponse(
        task_id=task.id,
        match_id=task.match_id,
        videos=videos_output,
    )
