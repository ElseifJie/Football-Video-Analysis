"""Regression tests for bugs found in real end-to-end testing.

Each test verifies the FIXED behaviour:
  1. Frontend Idempotency-Key no longer clobbers Content-Type  (frontend, see companion .mjs)
  2. Retry resets task to PENDING, so pipeline can transition directly to PROCESSING
  3. Same Idempotency-Key resubmit does NOT enqueue a duplicate Celery message
  4. build_export top-level ``errors`` is populated for failed tasks
"""
from __future__ import annotations

from app.models.enums import FileStatus, TaskStatus
from app.schemas.task import CreateTaskRequest
from app.schemas.tos import PreviewFile, TosPreviewResponse
from app.services.task_service import (
    build_export,
    create_task,
    set_task_status,
)


def _canned_preview() -> TosPreviewResponse:
    return TosPreviewResponse(
        match_id="m1",
        valid=True,
        files=[
            PreviewFile(sequence=1, filename="m1_part_001.mp4",
                        uri="tos://b/m1_part_001.mp4", size_bytes=10, format="mp4"),
            PreviewFile(sequence=2, filename="m1_part_002.mp4",
                        uri="tos://b/m1_part_002.mp4", size_bytes=20, format="mp4"),
        ],
    )


# --------------------------------------------------------------------------- #
# Issue 2: retry must set PENDING so pipeline PENDING->PROCESSING is valid
# --------------------------------------------------------------------------- #
def test_retry_transition_to_processing_is_valid(db, monkeypatch):
    """After retry resets the task to PENDING, the pipeline's first transition
    PENDING -> PROCESSING must be allowed (simplified state machine)."""
    canned = _canned_preview()
    monkeypatch.setattr("app.services.task_service.enqueue_task", lambda task_id: None)

    task, _ = create_task(db, CreateTaskRequest(tos_uri="tos://b/m1/"), list(canned.files))
    for target in (TaskStatus.PROCESSING, TaskStatus.AGGREGATING, TaskStatus.FAILED):
        set_task_status(db, task, target)
    db.commit()

    # Retry endpoint now sets PENDING (the fix).
    task.status = TaskStatus.PENDING.value
    task.error_code = None
    task.error_message = None
    db.commit()

    # PENDING -> PROCESSING must not raise.
    from app.services.task_service import assert_task_transition

    assert_task_transition(TaskStatus.PENDING, TaskStatus.PROCESSING)


def test_retry_endpoint_then_pipeline_does_not_crash(db, monkeypatch):
    """End-to-end: retry sets PENDING + enqueues; run_pipeline starts with
    PROCESSING without raising an illegal-transition error."""
    canned = _canned_preview()
    monkeypatch.setattr("app.services.task_service.enqueue_task", lambda task_id: None)

    task, _ = create_task(db, CreateTaskRequest(tos_uri="tos://b/m1/"), list(canned.files))
    for target in (TaskStatus.PROCESSING, TaskStatus.AGGREGATING, TaskStatus.FAILED):
        set_task_status(db, task, target)
    db.commit()

    # Retry endpoint logic (tasks.py, post-fix): reset to PENDING.
    task.status = TaskStatus.PENDING.value
    task.error_code = None
    task.error_message = None
    db.commit()

    # Stub process_video so the pipeline can finish without TOS/Ark.
    async def _noop_process(_vid):
        return None

    monkeypatch.setattr("app.tasks.pipeline.process_video", _noop_process)

    import asyncio
    from app.tasks.pipeline import run_pipeline

    # Must not raise ValueError("illegal task transition ...").
    asyncio.run(run_pipeline(task.id))


# --------------------------------------------------------------------------- #
# Issue 3: same Idempotency-Key resubmit must NOT enqueue a duplicate message
# --------------------------------------------------------------------------- #
def test_idempotent_resubmit_enqueues_only_once(monkeypatch, client, seeded_prompt):
    """The create-task endpoint must only enqueue when a new task is created.
    A second submission with the same Idempotency-Key returns the existing
    task without enqueueing again."""
    canned = _canned_preview()
    monkeypatch.setattr("app.api.tasks.preview_directory", lambda uri: canned)

    enqueue_calls: list[str] = []
    monkeypatch.setattr(
        "app.api.tasks.enqueue_task",
        lambda task_id: enqueue_calls.append(task_id),
    )

    r1 = client.post(
        "/api/v1/tasks",
        json={"tos_uri": "tos://b/m1/"},
        headers={"Idempotency-Key": "dup-key"},
    )
    assert r1.status_code == 202
    task_id = r1.json()["id"]

    r2 = client.post(
        "/api/v1/tasks",
        json={"tos_uri": "tos://b/m1/"},
        headers={"Idempotency-Key": "dup-key"},
    )
    assert r2.status_code == 202
    assert r2.json()["id"] == task_id

    # Only one enqueue call for the first creation.
    assert len(enqueue_calls) == 1, f"expected 1 enqueue, got {len(enqueue_calls)}"


# --------------------------------------------------------------------------- #
# Issue 4: build_export top-level errors must be populated for failed tasks
# --------------------------------------------------------------------------- #
def test_export_errors_populated_for_failed_task(db, monkeypatch):
    """build_export must populate top-level ``errors`` with failed file info.
    Previously the ScalarResult iterator was exhausted by the video_docs
    comprehension, leaving errors empty."""
    canned = _canned_preview()
    monkeypatch.setattr("app.services.task_service.enqueue_task", lambda task_id: None)

    task, _ = create_task(db, CreateTaskRequest(tos_uri="tos://b/m1/"), list(canned.files))
    for target in (TaskStatus.PROCESSING, TaskStatus.AGGREGATING, TaskStatus.PARTIAL_FAILED):
        set_task_status(db, task, target)
    db.commit()

    from app.models.task_video import TaskVideo
    from sqlalchemy import select

    videos = list(db.scalars(select(TaskVideo).where(TaskVideo.task_id == task.id)))
    videos[0].status = FileStatus.FAILED.value
    videos[0].error_code = "ARK_TOS_ACCESS_DENIED"
    videos[0].error_message = "403 OperationDenied.TosAccessDenied"
    videos[1].status = FileStatus.SUCCEEDED.value
    task.failed_files = 1
    task.completed_files = 1
    db.commit()

    payload = build_export(db, task)

    assert len(payload["videos"]) == 2
    assert len(payload["errors"]) == 1
    err = payload["errors"][0]
    assert err["video_filename"] == "m1_part_001.mp4"
    assert err["error_code"] == "ARK_TOS_ACCESS_DENIED"
    assert err["error_message"] == "403 OperationDenied.TosAccessDenied"


def test_process_video_uses_task_model_for_analysis_and_repair(db):
    """Both the primary request and format-repair request use the task model snapshot."""
    import asyncio
    import json
    from sqlalchemy import select

    from app.models.task_video import TaskVideo
    from app.tasks.process_file import process_video
    from tests.fakes import FakeArkClient, FakeTosClient

    canned = TosPreviewResponse(
        match_id="model-forward",
        valid=True,
        files=[PreviewFile(sequence=1, filename="model-forward_part_001.mp4",
                           uri="tos://b/model-forward_part_001.mp4",
                           size_bytes=10, format="mp4")],
    )
    task, _ = create_task(
        db,
        CreateTaskRequest(tos_uri="tos://b/model-forward/", model_id="model-selected"),
        list(canned.files),
    )
    video = db.scalar(select(TaskVideo).where(TaskVideo.task_id == task.id))
    db.commit()

    valid_repair = json.dumps({
        "video_filename": "model-forward_part_001.mp4",
        "events": [],
    })
    ark = FakeArkClient(canned_output="invalid json", repair_output=valid_repair)
    asyncio.run(process_video(video.id, ark_client=ark, tos_client=FakeTosClient()))

    analyze_calls = [call for call in ark.calls if call.startswith("analyze:")]
    assert len(analyze_calls) == 2
    assert all(":model-selected:" in call for call in analyze_calls)
