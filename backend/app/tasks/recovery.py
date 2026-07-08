"""Worker restart recovery (design doc §14.4).

On worker startup we scan the database for tasks that are not in a terminal
state and re-enqueue those without an in-flight Celery message. Stale
in-progress files are marked FAILED so the pipeline can retry them.

CANCELLING tasks are finalized as CANCELLED (we do not re-run them) to honor
the user's cancel intent.
"""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select

from app.core.config import settings
from app.core.logging import get_logger
from app.core.time import utcnow
from app.db.session import SessionLocal
from app.models.analysis_task import AnalysisTask
from app.models.enums import TASK_TERMINAL_STATES, FileStatus, TaskStatus
from app.models.task_video import TaskVideo
from app.services.task_service import (
    cancel_pending_files,
    recalc_task_progress,
    set_task_status,
)

logger = get_logger(__name__)

# States that mean "the pipeline was interrupted mid-flight" and should be
# reset to PENDING so the state machine can run from scratch.
_INFLIGHT_STATES = {
    TaskStatus.PROCESSING.value,
    TaskStatus.AGGREGATING.value,
    TaskStatus.DISCOVERING.value,  # legacy
    TaskStatus.QUEUED.value,        # legacy
}


def recover_inflight_tasks() -> int:
    """Re-enqueue non-terminal, non-cancelling tasks. Returns the count re-queued."""
    from app.tasks.celery_app import run_task_pipeline

    requeued = 0
    with SessionLocal() as db:
        tasks = list(db.scalars(
            select(AnalysisTask).where(~AnalysisTask.status.in_([t.value for t in TASK_TERMINAL_STATES]))
        ))
        for task in tasks:
            # Honor cancel intent: finalize cancelling tasks instead of re-running.
            if task.cancel_requested or task.status == TaskStatus.CANCELLING.value:
                set_task_status(db, task, TaskStatus.CANCELLING)
                cancel_pending_files(db, task)
                set_task_status(db, task, TaskStatus.CANCELLED)
                db.commit()
                logger.info("finalized cancelling task on recovery", extra={"task_id": task.id})
                continue

            _expire_stale_files(db, task.id)

            prev_status = task.status
            # Reset in-flight tasks to PENDING. This bypasses the state machine
            # (PROCESSING -> PENDING is normally illegal) because recovery is a
            # privileged operation that knows the task was interrupted.
            if task.status in _INFLIGHT_STATES:
                task.status = TaskStatus.PENDING.value
                task.started_at = None
                # Reset interrupted files to PENDING.
                for v in db.scalars(select(TaskVideo).where(TaskVideo.task_id == task.id)):
                    if v.status not in (FileStatus.SUCCEEDED.value, FileStatus.CANCELLED.value):
                        v.status = FileStatus.PENDING.value
                        v.progress = 0
                        v.attempt_count = 0
                        v.error_code = None
                        v.error_message = None
                        v.started_at = None
                recalc_task_progress(db, task)

            db.commit()
            run_task_pipeline.delay(task.id)
            requeued += 1
            logger.info("re-enqueued task on recovery", extra={"task_id": task.id, "prev_status": prev_status})
    return requeued


def _expire_stale_files(db, task_id: str) -> None:  # type: ignore[no-untyped-def]
    now = utcnow()
    cutoff = now - timedelta(seconds=settings.task_stale_timeout_seconds)
    videos = db.scalars(
        select(TaskVideo).where(
            TaskVideo.task_id == task_id,
            ~TaskVideo.status.in_([t.value for t in {FileStatus.SUCCEEDED, FileStatus.FAILED, FileStatus.CANCELLED}]),
        )
    )
    for v in videos:
        if v.started_at is not None and v.started_at < cutoff:
            v.status = FileStatus.FAILED.value
            v.error_code = "STALE"
            v.error_message = "file attempt stale after worker restart"
            v.finished_at = now
