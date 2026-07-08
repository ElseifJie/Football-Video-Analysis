"""Celery task for asynchronous video upload processing (Phase B).

Dispatched by POST /api/v1/matches/upload after files are saved to disk.
Updates progress in Redis via upload_job service so the frontend can poll.
Cleans up temp files in `finally`.
"""
from __future__ import annotations

import shutil

from app.core.logging import get_logger
from app.services.upload_job import (
    fail_upload_job,
    succeed_upload_job,
    update_progress,
)
from app.tasks.celery_app import celery_app

logger = get_logger(__name__)


@celery_app.task(name="app.tasks.upload_task.process_upload_job", bind=True)
def process_upload_job(
    self,  # type: ignore[no-untyped-def]
    upload_id: str,
    temp_dir: str,
    files: list[tuple[str, str, int]],  # (filename, temp_path, size)
) -> str:
    """Process uploaded files: validate, FFmpeg split, TOS upload, DB persist.

    Updates the Redis upload job progress at each phase boundary.
    On success marks the job SUCCEEDED with resulting match_ids.
    On failure marks the job FAILED with error details.
    Temp files are cleaned up in finally regardless of outcome.
    """
    from app.db.session import SessionLocal
    from app.services.upload_service import create_matches_from_upload

    logger.info("process_upload_job start id=%s files=%d", upload_id, len(files))

    try:
        update_progress(
            upload_id, status="PROCESSING", phase="VALIDATING", progress=2
        )

        with SessionLocal() as db:
            results = create_matches_from_upload(
                db,
                files,
                progress_cb=lambda phase, pct: update_progress(
                    upload_id, phase=phase, progress=pct
                ),
            )
            match_ids = [m.match_id for m, _ in results]
            db.commit()

        succeed_upload_job(upload_id, match_ids)
        logger.info(
            "process_upload_job succeeded id=%s match_ids=%s", upload_id, match_ids
        )
        return upload_id
    except Exception as e:
        fail_upload_job(upload_id, "UPLOAD_FAILED", str(e))
        logger.exception("process_upload_job failed id=%s", upload_id)
        raise
    finally:
        # Celery owns temp file lifecycle — always clean up.
        shutil.rmtree(temp_dir, ignore_errors=True)
