"""Match-level pipeline orchestration (design doc §7, §8).

Dispatches per-file processing concurrently (bounded by an asyncio semaphore
mirroring ``WORKER_CONCURRENCY`` at the file level), then aggregates results
into a final task status.
"""
from __future__ import annotations

import asyncio

from sqlalchemy import select

from app.core.config import settings
from app.core.logging import get_logger
from app.db.session import SessionLocal
from app.models.analysis_task import AnalysisTask
from app.models.enums import FileStatus, TaskStatus
from app.models.task_video import TaskVideo
from app.services.task_service import (
    cancel_pending_files,
    recalc_task_progress,
    set_task_status,
)
from app.tasks.process_file import process_video

logger = get_logger(__name__)


async def run_pipeline(task_id: str) -> None:
    """Entry point for the Celery task: orchestrates per-file processing and aggregates results."""
    with SessionLocal() as db:
        task = db.get(AnalysisTask, task_id)
        if task is None:
            logger.error("pipeline task not found", extra={"task_id": task_id})
            return

        if task.status in (TaskStatus.SUCCEEDED.value, TaskStatus.FAILED.value,
                            TaskStatus.CANCELLED.value, TaskStatus.PARTIAL_FAILED.value):
            logger.info("pipeline skipped terminal task", extra={"task_id": task_id})
            return

        # Honor cancel before any state transition: the task may already be in
        # CANCELLING (set by request_cancel), and CANCELLING -> PROCESSING is
        # not a valid transition — it would crash the worker and leave the task
        # stuck in CANCELLING.
        if task.cancel_requested:
            if task.status != TaskStatus.CANCELLING.value:
                set_task_status(db, task, TaskStatus.CANCELLING)
            cancel_pending_files(db, task)
            set_task_status(db, task, TaskStatus.CANCELLED)
            db.commit()
            return

        # Recover any non-terminal (and non-cancelled) files to a clean state.
        videos = list(db.scalars(select(TaskVideo).where(TaskVideo.task_id == task_id)))
        for v in videos:
            if v.status not in (FileStatus.SUCCEEDED.value, FileStatus.CANCELLED.value):
                v.status = FileStatus.PENDING.value
                v.progress = 0
                v.attempt_count = 0
                v.error_code = None
                v.error_message = None

        set_task_status(db, task, TaskStatus.PROCESSING)
        # Extract IDs while session is open (objects become detached after close).
        video_ids = [v.id for v in videos]
        db.commit()

    # Process files concurrently. Each file owns its own DB session/transaction.
    sem = asyncio.Semaphore(max(1, min(len(video_ids), settings.worker_concurrency)))

    async def _bounded(vid: str) -> None:
        async with sem:
            await process_video(vid)

    results = await asyncio.gather(
        *[_bounded(vid) for vid in video_ids], return_exceptions=True
    )
    # process_video handles its own retry/error path; any exception here is an
    # unexpected crash (e.g. DB connection lost). Log it so it's not silently
    # swallowed — the aggregate step will still mark non-terminal files as failed.
    for vid, res in zip(video_ids, results):
        if isinstance(res, BaseException):
            logger.error(
                "video processing crashed unexpectedly",
                extra={"video_id": vid, "error": str(res), "error_type": type(res).__name__},
            )

    await _aggregate(task_id)


async def _aggregate(task_id: str) -> None:
    with SessionLocal() as db:
        task = db.get(AnalysisTask, task_id)
        if task is None:
            return

        if task.cancel_requested:
            set_task_status(db, task, TaskStatus.CANCELLING)
            cancel_pending_files(db, task)
            set_task_status(db, task, TaskStatus.CANCELLED)
            db.commit()
            return

        set_task_status(db, task, TaskStatus.AGGREGATING)
        recalc_task_progress(db, task)
        db.commit()

        videos = list(db.scalars(select(TaskVideo).where(TaskVideo.task_id == task_id)))
        succeeded = sum(1 for v in videos if v.status == FileStatus.SUCCEEDED.value)
        failed = sum(1 for v in videos if v.status == FileStatus.FAILED.value)
        cancelled = sum(1 for v in videos if v.status == FileStatus.CANCELLED.value)
        # Files left in a non-terminal state (PENDING / intermediate) mean the
        # worker exited without finalizing them — e.g. an exception swallowed
        # by gather(return_exceptions=True). Treat them as failed so the task
        # is not reported SUCCEEDED while files are still PENDING.
        non_terminal = len(videos) - succeeded - failed - cancelled
        if non_terminal > 0:
            logger.warning(
                "aggregate found non-terminal files, treating as failed",
                extra={"task_id": task_id, "non_terminal": non_terminal},
            )
        effective_failed = failed + non_terminal

        if effective_failed == len(videos) - cancelled and succeeded == 0:
            set_task_status(db, task, TaskStatus.FAILED)
        elif effective_failed > 0 or cancelled > 0:
            set_task_status(db, task, TaskStatus.PARTIAL_FAILED)
        else:
            set_task_status(db, task, TaskStatus.SUCCEEDED)

        recalc_task_progress(db, task)
        db.commit()
        logger.info(
            "pipeline finished",
            extra={
                "task_id": task_id,
                "status": task.status,
                "succeeded": succeeded,
                "failed": effective_failed,
                "non_terminal": non_terminal,
            },
        )
