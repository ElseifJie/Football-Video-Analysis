"""Task CRUD, state machine and event persistence (design doc §8, §10).

Pure DB-layer helpers shared by the REST API and the Celery worker. Celery
enqueue is performed via a lazy import to avoid an import cycle.
"""
from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import (
    AppError,
    PromptNotFoundError,
    TaskNotFoundError,
)
from app.core.time import utcnow
from app.models.analysis_task import AnalysisTask
from app.models.detected_event import DetectedEvent
from app.models.enums import (
    FILE_TERMINAL_STATES,
    FileStatus,
    TASK_TERMINAL_STATES,
    TaskStatus,
)
from app.models.event_relation import EventRelation
from app.models.prompt_template import PromptTemplate
from app.models.task_video import TaskVideo
from app.schemas.task import CreateTaskRequest, PreprocessingConfig, TaskListFilters
from app.services.events.catalog import get_catalog
from app.services.events.rules import is_formal_event
from app.services.summary import build_export, build_summary


def _new_id() -> str:
    return uuid.uuid4().hex


# --------------------------------------------------------------------------- #
# Task lifecycle helpers
# --------------------------------------------------------------------------- #
VALID_TASK_TRANSITIONS: dict[TaskStatus, set[TaskStatus]] = {
    # New tasks go directly PENDING -> PROCESSING. DISCOVERING/QUEUED are kept
    # only as legacy source states so old DB rows can still be recovered.
    TaskStatus.PENDING: {TaskStatus.PROCESSING, TaskStatus.CANCELLING, TaskStatus.FAILED},
    TaskStatus.DISCOVERING: {TaskStatus.PROCESSING, TaskStatus.CANCELLING, TaskStatus.FAILED},
    TaskStatus.QUEUED: {TaskStatus.PROCESSING, TaskStatus.CANCELLING, TaskStatus.FAILED},
    TaskStatus.PROCESSING: {
        TaskStatus.AGGREGATING,
        TaskStatus.PARTIAL_FAILED,
        TaskStatus.FAILED,
        TaskStatus.CANCELLING,
    },
    TaskStatus.AGGREGATING: {
        TaskStatus.SUCCEEDED,
        TaskStatus.PARTIAL_FAILED,
        TaskStatus.FAILED,
        TaskStatus.CANCELLING,
    },
    TaskStatus.CANCELLING: {TaskStatus.CANCELLED},
}


def assert_task_transition(current: TaskStatus, target: TaskStatus) -> None:
    """Raise ValueError if *current* → *target* is not a valid state-machine transition."""
    allowed = VALID_TASK_TRANSITIONS.get(current, set())
    if target not in allowed and target != current:
        # Terminal/cancelled targets are always allowed from any non-terminal state.
        if target == TaskStatus.CANCELLED and current not in TASK_TERMINAL_STATES:
            return
        raise ValueError(f"illegal task transition {current.value} -> {target.value}")


def set_task_status(db: Session, task: AnalysisTask, target: TaskStatus, error: AppError | None = None) -> None:
    """Transition *task* to *target*, validating the transition and updating timestamps."""
    current = TaskStatus(task.status)
    assert_task_transition(current, target)
    task.status = target.value
    now = utcnow()
    if target == TaskStatus.PROCESSING and task.started_at is None:
        task.started_at = now
    if target in TASK_TERMINAL_STATES:
        task.finished_at = now
        task.progress = 100 if target == TaskStatus.SUCCEEDED else task.progress
    if error is not None:
        task.error_code = error.code
        task.error_message = error.message


def recalc_task_progress(db: Session, task: AnalysisTask) -> None:
    """Recompute task progress as weighted average of file progress."""
    videos = db.scalars(select(TaskVideo).where(TaskVideo.task_id == task.id))
    files = list(videos)
    if not files:
        return
    total = sum(min(100, f.progress) for f in files)
    task.progress = int(total / len(files))
    task.completed_files = sum(1 for f in files if f.status == FileStatus.SUCCEEDED.value)
    task.failed_files = sum(1 for f in files if f.status == FileStatus.FAILED.value)


# --------------------------------------------------------------------------- #
# File lifecycle
# --------------------------------------------------------------------------- #
def set_file_status(
    db: Session,
    video: TaskVideo,
    target: FileStatus,
    *,
    progress: int | None = None,
    error: AppError | None = None,
) -> None:
    """Transition *video* to *target* status, updating progress and task-level aggregate."""
    video.status = target.value
    now = utcnow()
    if target == FileStatus.TRANSCODING and video.started_at is None:
        video.started_at = now
    if target in FILE_TERMINAL_STATES:
        video.finished_at = now
        if progress is None:
            progress = 100 if target == FileStatus.SUCCEEDED else video.progress
    if progress is not None:
        video.progress = max(video.progress, min(100, progress))
    if error is not None:
        video.error_code = error.code
        video.error_message = error.message
    elif target == FileStatus.SUCCEEDED:
        video.error_code = None
        video.error_message = None
    # Re-calculate task-level progress after each file update
    task = db.get(AnalysisTask, video.task_id)
    if task is not None:
        recalc_task_progress(db, task)


# --------------------------------------------------------------------------- #
# CRUD
# --------------------------------------------------------------------------- #
def get_task(db: Session, task_id: str) -> AnalysisTask:
    """Return the task with *task_id*, raising TaskNotFoundError if absent."""
    task = db.get(AnalysisTask, task_id)
    if task is None:
        raise TaskNotFoundError(f"task {task_id} not found")
    return task


def list_tasks(db: Session, filters: TaskListFilters) -> tuple[list[AnalysisTask], int]:
    """Paginated task listing with optional status/keyword filters. Returns (rows, total)."""
    stmt = select(AnalysisTask)
    if filters.status:
        stmt = stmt.where(AnalysisTask.status == filters.status.value)
    if filters.keyword:
        like = f"%{filters.keyword}%"
        stmt = stmt.where(
            (AnalysisTask.match_id.like(like)) | (AnalysisTask.tos_uri.like(like))
        )
    stmt = stmt.order_by(AnalysisTask.created_at.desc())

    count_stmt = select(func.count()).select_from(stmt.subquery())
    total = db.scalar(count_stmt) or 0

    page = max(1, filters.page)
    page_size = max(1, min(100, filters.page_size))
    stmt = stmt.offset((page - 1) * page_size).limit(page_size)
    return list(db.scalars(stmt)), total


def _resolve_prompt(db: Session, template_id: str | None) -> PromptTemplate:
    if template_id:
        tpl = db.get(PromptTemplate, template_id)
        if tpl is None:
            raise PromptNotFoundError(f"prompt template {template_id} not found")
        return tpl
    default = db.scalars(
        select(PromptTemplate).where(PromptTemplate.is_default.is_(True)).limit(1)
    ).first()
    if default is not None:
        return default
    # Fall back to the most recently updated template.
    any_tpl = db.scalars(select(PromptTemplate).order_by(PromptTemplate.updated_at.desc()).limit(1)).first()
    if any_tpl is None:
        from app.services.ark.prompt import load_default_prompt
        # Bootstrap an in-memory default; not persisted here.
        any_tpl = PromptTemplate(
            id=_new_id(), name="默认模板", content=load_default_prompt(),
            version=1, is_default=True,
        )
    return any_tpl


def _preprocess_config_dict(cfg: PreprocessingConfig) -> dict[str, Any]:
    out: dict[str, Any] = {"mode": cfg.mode}
    if cfg.mode == "token_budget":
        if cfg.max_video_tokens is not None:
            out["max_video_tokens"] = cfg.max_video_tokens
        if cfg.min_frames is not None:
            out["min_frames"] = cfg.min_frames
    elif cfg.fps is not None:
        out["fps"] = cfg.fps
    return out


def create_task(
    db: Session,
    request: CreateTaskRequest,
    preview_files: list[Any],
    idempotency_key: str | None = None,
) -> tuple[AnalysisTask, bool]:
    """Persist task + immutable file snapshot + prompt snapshot (§7.2).

    ``preview_files`` is the server-side re-preview result (list of
    ``PreviewFile``); callers must not trust the front-end list.

    Returns ``(task, created)`` where ``created`` is ``False`` when an
    existing task matched the ``idempotency_key`` (idempotent reuse).
    """
    if idempotency_key:
        existing = db.scalars(
            select(AnalysisTask).where(AnalysisTask.idempotency_key == idempotency_key).limit(1)
        ).first()
        if existing is not None:
            return existing, False

    template = _resolve_prompt(db, request.prompt_template_id)

    task_id = _new_id()
    task = AnalysisTask(
        id=task_id,
        tos_uri=request.tos_uri,
        match_id=_match_id_of(preview_files),
        status=TaskStatus.PENDING.value,
        progress=0,
        total_files=len(preview_files),
        completed_files=0,
        failed_files=0,
        prompt_template_id=template.id,
        prompt_name_snapshot=template.name,
        prompt_content_snapshot=template.content,
        prompt_version_snapshot=template.version,
        model_id="",  # filled at enqueue from settings
        event_rule_version=get_catalog().version,
        preprocess_mode=request.preprocessing.mode,
        preprocess_config=_preprocess_config_dict(request.preprocessing),
        cancel_requested=False,
        idempotency_key=idempotency_key,
    )
    # model_id cannot be read from settings at import time in tests; set now.
    from app.core.config import settings
    task.model_id = request.model_id or settings.ark_model_id

    db.add(task)
    for pf in preview_files:
        video = TaskVideo(
            id=_new_id(),
            task_id=task_id,
            sequence=pf.sequence,
            object_key=_object_key_from_uri(pf.uri),
            source_uri=pf.uri,
            filename=pf.filename,
            format=pf.format,
            size_bytes=pf.size_bytes,
            status=FileStatus.PENDING.value,
            progress=0,
            attempt_count=0,
        )
        db.add(video)
    db.flush()
    return task, True


def _match_id_of(preview_files: list[Any]) -> str | None:
    from app.services.video.filename import parse_filename
    for f in preview_files:
        p = parse_filename(f.filename)
        if p:
            return p.match_id
    return None


def _object_key_from_uri(uri: str) -> str:
    if "://" in uri:
        body = uri.split("://", 1)[1]
        if "/" in body:
            return body.split("/", 1)[1]
    return uri


def enqueue_task(task_id: str) -> None:
    """Lazy import + send the task to Celery."""
    from app.tasks.celery_app import run_task_pipeline

    run_task_pipeline.delay(task_id)


# --------------------------------------------------------------------------- #
# Event persistence (§7.4 rule 3, one successful attempt = one transaction)
# --------------------------------------------------------------------------- #
def persist_events(
    db: Session,
    task: AnalysisTask,
    video: TaskVideo,
    model_output: Any,
) -> int:
    """Dedup, filter formal events and persist rows. Returns count stored."""
    from app.services.events.rules import deduplicate_events

    raw_events = [
        e.model_dump() if hasattr(e, "model_dump") else dict(e)
        for e in (model_output.events or [])
    ]
    # Drop non-formal (replays, overturned goals, incomplete substitutions).
    formal = [e for e in raw_events if is_formal_event(e, e.get("event_code", ""))]
    dedup = deduplicate_events(formal)

    for ev in dedup.kept:
        event_id = _new_id()
        db.add(
            DetectedEvent(
                id=event_id,
                task_id=task.id,
                video_id=video.id,
                event_ref=ev.get("event_ref"),
                event_code=ev["event_code"],
                priority=get_catalog().by_code[ev["event_code"]].priority,
                start_time_ms=ev["start_time_ms"],
                key_moment_ms=ev["key_moment_ms"],
                end_time_ms=ev["end_time_ms"],
                confidence=ev["confidence"],
                description=ev["description"],
                attributes=ev.get("attributes"),
                dedup_metadata=ev.get("dedup_metadata"),
            )
        )
    db.flush()
    # Persist relations among newly inserted events for this video.
    _persist_relations(db, video.id, dedup.kept)
    return len(dedup.kept)


def _persist_relations(db: Session, video_id: str, kept_events: list[dict[str, Any]]) -> None:
    ev_ids_by_ref: dict[str, str] = {}
    # We need event ids; re-query the just-flushed events for this video.
    rows = db.scalars(
        select(DetectedEvent).where(DetectedEvent.video_id == video_id)
    )
    for ev in rows:
        if ev.event_ref:
            ev_ids_by_ref[ev.event_ref] = ev.id

    for ev in kept_events:
        src_ref = ev.get("event_ref")
        src_id = ev_ids_by_ref.get(src_ref) if src_ref else None
        if not src_id:
            continue
        for rel in ev.get("relations", []) or []:
            tgt_ref = rel.get("target_event_ref")
            tgt_id = ev_ids_by_ref.get(tgt_ref) if tgt_ref else None
            if not tgt_id:
                continue
            db.add(
                EventRelation(
                    id=_new_id(),
                    source_event_id=src_id,
                    target_event_id=tgt_id,
                    relation_type=rel.get("relation_type", ""),
                )
            )
    db.flush()


# --------------------------------------------------------------------------- #
# Cancel / retry
# --------------------------------------------------------------------------- #
def request_cancel(db: Session, task: AnalysisTask) -> None:
    """Mark *task* as cancel-requested and transition to CANCELLING if still active."""
    task.cancel_requested = True
    if TaskStatus(task.status) not in TASK_TERMINAL_STATES and task.status != TaskStatus.CANCELLING.value:
        task.status = TaskStatus.CANCELLING.value


def cancel_pending_files(db: Session, task: AnalysisTask) -> None:
    """Mark non-terminal files as cancelled (called when task enters CANCELLED)."""
    videos = db.scalars(select(TaskVideo).where(TaskVideo.task_id == task.id))
    for v in videos:
        if v.status not in FILE_TERMINAL_STATES:
            v.status = FileStatus.CANCELLED.value
            v.finished_at = utcnow()


def collect_failed_files(db: Session, task: AnalysisTask) -> list[TaskVideo]:
    """Return all videos of *task* whose status is FAILED."""
    return list(
        db.scalars(
            select(TaskVideo)
            .where(TaskVideo.task_id == task.id, TaskVideo.status == FileStatus.FAILED.value)
        )
    )


def reset_file_for_retry(video: TaskVideo) -> None:
    """Reset *video* to PENDING with zeroed progress and error fields for a fresh retry."""
    video.status = FileStatus.PENDING.value
    video.progress = 0
    video.error_code = None
    video.error_message = None
    video.attempt_count = 0
    video.started_at = None
    video.finished_at = None


def delete_task(db: Session, task: AnalysisTask) -> None:
    """Delete task and all associated records (cascade handles children)."""
    db.delete(task)


# Re-export for convenience.
__all__ = [
    "build_export",
    "build_summary",
    "cancel_pending_files",
    "collect_failed_files",
    "create_task",
    "delete_task",
    "enqueue_task",
    "get_task",
    "list_tasks",
    "persist_events",
    "recalc_task_progress",
    "request_cancel",
    "reset_file_for_retry",
    "set_file_status",
    "set_task_status",
]
