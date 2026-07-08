"""Celery application and task entrypoints (design doc §6, §8).

The broker/result backend point at Redis. The ``run_task_pipeline`` task is the
single entrypoint dispatched from the API on task creation. Worker recovery
runs once on worker startup via the ``@worker_process_init`` signal.
"""
from __future__ import annotations

import asyncio

from celery import Celery, signals

from app.core.config import settings
from app.core.logging import get_logger, setup_logging

logger = get_logger(__name__)

celery_app = Celery(
    "football_video_analysis",
    include=["app.tasks.pipeline", "app.tasks.upload_task"],
)
celery_app.conf.broker_url = settings.broker_url
celery_app.conf.result_backend = settings.result_backend
celery_app.conf.task_acks_late = True
celery_app.conf.task_reject_on_worker_lost = True
celery_app.conf.worker_prefetch_multiplier = 1
celery_app.conf.task_track_started = True
celery_app.conf.broker_connection_retry_on_startup = True


@signals.worker_process_init.connect
def _on_worker_init(**_kwargs):  # type: ignore[no-untyped-def]
    # Keep Celery's own handlers (which write to the worker log file) and
    # add our JSON handler alongside them so our pipeline logs are visible.
    setup_logging("INFO", clear_existing=False)
    from app.db.session import init_db

    init_db()
    # Recover in-flight tasks on startup (design doc §14.4).
    try:
        from app.tasks.recovery import recover_inflight_tasks

        recover_inflight_tasks()
    except Exception as e:  # pragma: no cover - defensive
        logger.error("recovery failed", extra={"error": str(e)})


@celery_app.task(name="app.tasks.celery_app.run_task_pipeline", bind=True)
def run_task_pipeline(self, task_id: str) -> str:  # type: ignore[no-untyped-def]
    """Dispatch a full match-analysis pipeline for ``task_id``."""
    from app.tasks.pipeline import run_pipeline

    asyncio.run(run_pipeline(task_id))
    return task_id
