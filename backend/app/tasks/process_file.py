"""Single-file processing pipeline (design doc §7.3, §14).

Stages per file:
  AVI -> download -> transcode -> upload derived MP4
  MP4 -> use source URI directly
  register with Ark Files API -> wait active -> build prompt ->
  stream-analyze -> parse/validate -> (one repair retry) -> dedup -> persist

Retries: the whole file is retried up to ``TASK_MAX_RETRIES`` for retryable
errors with exponential backoff + jitter (§14.1). Non-retryable errors fail fast.
"""
from __future__ import annotations

import asyncio
import os
import random
import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import AppError, is_retryable
from app.core.logging import get_logger
from app.core.time import utcnow
from app.db.session import SessionLocal
from app.models.analysis_attempt import AnalysisAttempt
from app.models.analysis_task import AnalysisTask
from app.models.enums import AttemptStage, AttemptStatus, FileStatus
from app.models.task_video import TaskVideo
from app.services.ark.client import ArkVideoClient, build_preprocess_config
from app.services.ark.parse import parse_model_output
from app.services.ark.prompt import FileMetadata, build_prompt, build_repair_prompt
from app.services.task_service import persist_events, set_file_status
from app.services.tos.client import DerivedLocation, TosStorageClient, derived_object_key
from app.services.tos.uri import parse_tos_uri
from app.services.video.transcode import ensure_temp_dir, transcode_avi_to_mp4

logger = get_logger(__name__)


def _backoff_seconds(attempt: int) -> float:
    # 5s, 20s, 60s with jitter (§14.1).
    base = [5, 20, 60][min(attempt, 2)]
    return base + random.uniform(0, 1.5)


async def process_video(
    video_id: str,
    ark_client: ArkVideoClient | None = None,
    tos_client: TosStorageClient | None = None,
) -> None:
    """Process one video end-to-end with retries. Commits its own transaction."""
    ark = ark_client or ArkVideoClient()
    tos = tos_client or TosStorageClient()

    with SessionLocal() as db:
        video = db.get(TaskVideo, video_id)
        if video is None:
            logger.error("video not found", extra={"video_id": video_id})
            return
        task = db.get(AnalysisTask, video.task_id)
        if task is None:
            return

        if task.cancel_requested or video.status == FileStatus.CANCELLED.value:
            set_file_status(db, video, FileStatus.CANCELLED)
            db.commit()
            return

        preprocess_cfg = _task_preprocess_config(task)

        last_error: AppError | Exception | None = None
        for attempt_no in range(1, settings.task_max_retries + 1):
            video.attempt_count = attempt_no
            attempt = AnalysisAttempt(
                id=uuid.uuid4().hex,
                video_id=video.id,
                attempt_no=attempt_no,
                stage=AttemptStage.INFER.value,
                status=AttemptStatus.RUNNING.value,
                started_at=utcnow(),
            )
            db.add(attempt)
            db.flush()
            try:
                model_output = await _run_stages(db, task, video, ark, tos, preprocess_cfg, attempt)
                persist_events(db, task, video, model_output)
                attempt.status = AttemptStatus.SUCCEEDED.value
                attempt.finished_at = utcnow()
                set_file_status(db, video, FileStatus.SUCCEEDED, progress=100)
                db.commit()
                logger.info(
                    "video succeeded",
                    extra={"task_id": task.id, "video_id": video.id, "attempt_no": attempt_no},
                )
                return
            except _Cancelled as e:
                set_file_status(db, video, FileStatus.CANCELLED, error=_as_app_error(e))
                attempt.status = AttemptStatus.SKIPPED.value
                attempt.finished_at = utcnow()
                db.commit()
                return
            except Exception as e:
                last_error = e
                attempt.status = AttemptStatus.FAILED.value
                attempt.error_code = _err_code(e)
                attempt.error_message = str(e)[:500]
                attempt.finished_at = utcnow()
                db.commit()
                if not is_retryable(e) or attempt_no >= settings.task_max_retries:
                    break
                logger.warning(
                    "video attempt failed, retrying",
                    extra={
                        "task_id": task.id, "video_id": video.id,
                        "attempt_no": attempt_no, "error": str(e),
                    },
                )
                set_file_status(db, video, FileStatus.RETRY_WAIT)
                db.commit()
                await asyncio.sleep(_backoff_seconds(attempt_no))

        # All retries exhausted or non-retryable.
        err = _as_app_error(last_error) if last_error else None
        set_file_status(db, video, FileStatus.FAILED, error=err)
        db.commit()
        logger.error(
            "video failed",
            extra={"task_id": task.id, "video_id": video.id, "error": str(last_error)},
        )


def _task_preprocess_config(task: AnalysisTask) -> dict[str, Any]:
    if task.preprocess_config:
        cfg = dict(task.preprocess_config)
        mode = cfg.get("mode", task.preprocess_mode)
        video: dict[str, Any] = {}
        if mode == "fps":
            if "fps" in cfg:
                video["fps"] = cfg["fps"]
            else:
                video["fps"] = settings.ark_video_fps
        else:
            video["max_video_tokens"] = cfg.get("max_video_tokens", settings.ark_max_video_tokens)
            video["min_frames"] = cfg.get("min_frames", settings.ark_min_frames)
        return {"video": video}
    return build_preprocess_config()


async def _run_stages(
    db: Session,
    task: AnalysisTask,
    video: TaskVideo,
    ark: ArkVideoClient,
    tos: TosStorageClient,
    preprocess_cfg: dict[str, Any],
    attempt: AnalysisAttempt,
) -> Any:
    """Execute all stages for one attempt; raises on failure."""
    uri = parse_tos_uri(video.source_uri)
    tmp_dir = ensure_temp_dir(settings.transcode_tmp_dir)
    local_paths_to_clean: list[str] = []

    try:
        # Stage 1: transcode AVI sources to MP4 in TOS; MP4 sources are
        # registered with Ark directly via their TOS URI (no local download).
        set_file_status(db, video, FileStatus.TRANSCODING, progress=5)
        db.commit()

        if video.format == "avi":
            local_source = os.path.join(tmp_dir, f"{video.id}_src.{video.format}")
            local_video = os.path.join(tmp_dir, f"{video.id}.mp4")
            tos.get_object_to_file(uri.bucket, video.object_key, local_source)
            local_paths_to_clean.append(local_source)
            transcode_avi_to_mp4(local_source, local_video)
            local_paths_to_clean.append(local_video)
            # Persist derived MP4 to TOS; Ark reads the transcoded file from there.
            derived_key = derived_object_key(task.id, f"{video.id}.mp4")
            derived_bucket = _derived_bucket(uri)
            tos.put_object_from_file(derived_bucket, derived_key, local_video)
            video.derived_uri = DerivedLocation(bucket=derived_bucket, key=derived_key).uri
            db.commit()
            analyze_tos_uri = video.derived_uri
        else:
            analyze_tos_uri = video.source_uri

        _check_cancel(task)

        # Stage 2: register TOS URI with Ark Files API (no local upload).
        set_file_status(db, video, FileStatus.REGISTERING, progress=20)
        db.commit()
        file_res = await ark.register_file(
            analyze_tos_uri,
            preprocess_config=preprocess_cfg,
        )
        video.ark_file_id = file_res.file_id
        attempt.ark_request_id = file_res.file_id
        db.commit()

        _check_cancel(task)

        # Stage 3: wait for preprocessing.
        set_file_status(db, video, FileStatus.PREPROCESSING, progress=45)
        db.commit()
        await ark.wait_for_processing(file_res.file_id)

        _check_cancel(task)

        # Stage 4: analyze.
        set_file_status(db, video, FileStatus.ANALYZING, progress=65)
        db.commit()
        prompt = build_prompt(
            task.prompt_content_snapshot or "",
            FileMetadata(filename=video.filename, sequence=video.sequence, duration_ms=video.duration_ms),
        )
        result = await ark.analyze(file_res.file_id, prompt, model_id=task.model_id)
        attempt.raw_response = result.text[:200000]  # cap stored raw size
        attempt.usage_json = result.usage or None
        attempt.ark_request_id = result.request_id or attempt.ark_request_id
        db.commit()

        # Stage 5: validate.
        set_file_status(db, video, FileStatus.VALIDATING, progress=90)
        db.commit()
        parsed = parse_model_output(result.text, video.filename)
        if parsed.needs_repair:
            logger.warning(
                "model output parse failed, attempting repair",
                extra={
                    "task_id": task.id,
                    "video_id": video.id,
                    "errors": parsed.errors[:3],
                    "raw_excerpt": (result.text or "")[:500],
                },
            )
            parsed = await _repair_once(ark, video, parsed, attempt, task.model_id)
        if not parsed.ok or parsed.output is None:
            from app.core.errors import ModelOutputInvalidError

            raise ModelOutputInvalidError("; ".join(parsed.errors[:5]))
        return parsed.output
    finally:
        for p in local_paths_to_clean:
            try:
                if os.path.exists(p):
                    os.remove(p)
            except OSError:
                pass


async def _repair_once(
    ark: ArkVideoClient,
    video: TaskVideo,
    parsed: Any,
    attempt: AnalysisAttempt,
    model_id: str,
) -> Any:
    repair_id = uuid.uuid4().hex
    repair = AnalysisAttempt(
        id=repair_id,
        video_id=video.id,
        attempt_no=attempt.attempt_no,
        stage=AttemptStage.REPAIR.value,
        status=AttemptStatus.RUNNING.value,
        started_at=utcnow(),
    )
    from app.db.session import SessionLocal

    with SessionLocal() as db:
        db.add(repair)
        db.commit()
    # repair is detached after the session closed; reuse the local repair_id
    # below (expire_on_commit would make repair.id raise DetachedInstanceError).
    try:
        repair_prompt = build_repair_prompt(parsed.raw_text, parsed.errors)
        result = await ark.analyze(video.ark_file_id, repair_prompt, model_id=model_id)
        parsed_repair = parse_model_output(result.text, video.filename)
        with SessionLocal() as db:
            attempt_row = db.get(AnalysisAttempt, repair_id)
            if attempt_row is not None:
                attempt_row.raw_response = result.text[:200000]
                attempt_row.usage_json = result.usage or None
                if result.request_id:
                    attempt_row.ark_request_id = result.request_id
                attempt_row.status = (
                    AttemptStatus.SUCCEEDED.value
                    if parsed_repair.ok
                    else AttemptStatus.FAILED.value
                )
                attempt_row.error_code = (
                    None if parsed_repair.ok else "MODEL_OUTPUT_INVALID"
                )
                attempt_row.error_message = (
                    None if parsed_repair.ok else "; ".join(parsed_repair.errors[:3])[:500]
                )
                attempt_row.finished_at = utcnow()
                db.commit()
        return parsed_repair
    except Exception:
        with SessionLocal() as db:
            attempt_row = db.get(AnalysisAttempt, repair_id)
            if attempt_row is not None:
                attempt_row.status = AttemptStatus.FAILED.value
                attempt_row.finished_at = utcnow()
                db.commit()
        raise


def _derived_bucket(uri: Any) -> str:
    return settings.tos_bucket or uri.bucket


def _check_cancel(task: AnalysisTask) -> None:
    if task.cancel_requested:
        raise _Cancelled("task cancel requested")


class _Cancelled(Exception):
    pass


def _as_app_error(e: BaseException | None) -> AppError | None:
    if e is None:
        return None
    if isinstance(e, AppError):
        return e
    return AppError(str(e))


def _err_code(e: BaseException) -> str:
    if isinstance(e, AppError):
        return e.code
    return "INTERNAL_ERROR"
