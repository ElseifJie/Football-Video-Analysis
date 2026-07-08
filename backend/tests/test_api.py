"""API integration tests with fake TOS/Ark clients (§18.2)."""
from app.models.enums import FileStatus, TaskStatus
from app.schemas.tos import PreviewFile, TosPreviewResponse
from app.services.tos.client import TosStorageClient
from tests.fakes import FakeTosClient


def _seed_tos(fake: FakeTosClient):
    fake.add("my-bucket", "matches/m1/m1_part_001.mp4", size=1000)
    fake.add("my-bucket", "matches/m1/m1_part_002.mp4", size=2000)


def test_tos_preview_lists_and_validates(monkeypatch):
    fake = FakeTosClient()
    _seed_tos(fake)
    monkeypatch.setattr(
        "app.services.tos.preview.TosStorageClient", lambda: TosStorageClient(client=fake)
    )

    from app.services.tos.preview import preview_directory

    res = preview_directory("tos://my-bucket/matches/m1/")
    assert res.valid
    assert res.match_id == "m1"
    assert [f.sequence for f in res.files] == [1, 2]
    assert res.files[0].format == "mp4"


def test_tos_preview_detects_gap(monkeypatch):
    fake = FakeTosClient()
    fake.add("b", "p/m_part_001.mp4")
    fake.add("b", "p/m_part_003.mp4")  # gap
    monkeypatch.setattr(
        "app.services.tos.preview.TosStorageClient", lambda: TosStorageClient(client=fake)
    )
    from app.services.tos.preview import preview_directory

    res = preview_directory("tos://b/p/")
    assert not res.valid
    assert any("gap" in e for e in res.errors)


def test_health_live(client):
    r = client.get("/health/live")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_prompt_template_crud(client, seeded_prompt):
    # List
    r = client.get("/api/v1/prompt-templates")
    assert r.status_code == 200
    assert len(r.json()) >= 1

    # Create
    r = client.post("/api/v1/prompt-templates", json={"name": "战术模板", "content": "侧重战术分析"})
    assert r.status_code == 201
    tpl_id = r.json()["id"]
    version = r.json()["version"]

    # Update
    r = client.put(
        f"/api/v1/prompt-templates/{tpl_id}",
        json={"name": "战术模板V2", "content": "更新", "version": version},
    )
    assert r.status_code == 200
    assert r.json()["name"] == "战术模板V2"
    assert r.json()["version"] == version + 1

    # A stale editor cannot overwrite the newer revision.
    stale = client.put(
        f"/api/v1/prompt-templates/{tpl_id}",
        json={"name": "过期更新", "content": "旧内容", "version": version},
    )
    assert stale.status_code == 409
    assert stale.json()["code"] == "PROMPT_VERSION_CONFLICT"

    # Set default
    r = client.post(f"/api/v1/prompt-templates/{tpl_id}/set-default")
    assert r.status_code == 200
    assert r.json()["is_default"] is True


def test_create_task_returns_202_and_persists(monkeypatch, client, seeded_prompt):
    # Stub server-side preview to avoid touching TOS.
    canned = TosPreviewResponse(
        match_id="m1",
        valid=True,
        files=[
            PreviewFile(sequence=1, filename="m1_part_001.mp4", uri="tos://b/m1_part_001.mp4", size_bytes=10, format="mp4"),
            PreviewFile(sequence=2, filename="m1_part_002.mp4", uri="tos://b/m1_part_002.mp4", size_bytes=20, format="mp4"),
        ],
    )
    monkeypatch.setattr("app.api.tasks.preview_directory", lambda uri: canned)
    monkeypatch.setattr("app.api.tasks.enqueue_task", lambda task_id: None)

    r = client.post(
        "/api/v1/tasks",
        json={
            "tos_uri": "tos://b/m1/",
            "prompt_template_id": seeded_prompt.id,
            "preprocessing": {"mode": "token_budget", "max_video_tokens": 200000, "min_frames": 16},
        },
        headers={"Idempotency-Key": "k-1"},
    )
    assert r.status_code == 202
    body = r.json()
    assert body["status"] == TaskStatus.PENDING.value
    assert body["total_files"] == 2
    task_id = body["id"]

    # Detail includes the snapshot.
    r = client.get(f"/api/v1/tasks/{task_id}")
    assert r.status_code == 200
    detail = r.json()
    assert detail["model_id"] == "doubao-seed-2-1-pro-260628"
    assert len(detail["videos"]) == 2
    assert detail["videos"][0]["sequence"] == 1

    # Idempotency returns the same task.
    r2 = client.post(
        "/api/v1/tasks",
        json={"tos_uri": "tos://b/m1/", "preprocessing": {"mode": "token_budget"}},
        headers={"Idempotency-Key": "k-1"},
    )
    assert r2.json()["id"] == task_id


def test_task_list_and_cancel(monkeypatch, client, seeded_prompt):
    canned = TosPreviewResponse(
        match_id="m1", valid=True,
        files=[PreviewFile(sequence=1, filename="m1_part_001.mp4", uri="tos://b/m1_part_001.mp4", size_bytes=10, format="mp4")],
    )
    monkeypatch.setattr("app.api.tasks.preview_directory", lambda uri: canned)
    monkeypatch.setattr("app.api.tasks.enqueue_task", lambda task_id: None)

    create = client.post("/api/v1/tasks", json={"tos_uri": "tos://b/m1/"})
    task_id = create.json()["id"]

    r = client.get("/api/v1/tasks")
    assert r.status_code == 200
    body = r.json()
    assert body["total"] >= 1
    assert any(t["id"] == task_id for t in body["items"])

    r = client.post(f"/api/v1/tasks/{task_id}/cancel")
    assert r.status_code == 200
    assert r.json()["cancel_requested"] is True


def test_results_summary_backfills_zero_rows(monkeypatch, client, seeded_prompt):
    from app.db.session import SessionLocal
    from app.services.task_service import create_task, set_task_status
    from app.models.enums import TaskStatus

    canned = TosPreviewResponse(
        match_id="m1", valid=True,
        files=[PreviewFile(sequence=1, filename="m1_part_001.mp4", uri="tos://b/m1_part_001.mp4", size_bytes=10, format="mp4")],
    )
    monkeypatch.setattr("app.services.task_service.enqueue_task", lambda task_id: None)

    with SessionLocal() as db:
        task, _ = create_task(db, __import__("app.schemas.task", fromlist=["CreateTaskRequest"]).CreateTaskRequest(
            tos_uri="tos://b/m1/", prompt_template_id=seeded_prompt.id
        ), list(canned.files))
        # Walk through the state machine: PENDING→PROCESSING→AGGREGATING→SUCCEEDED.
        for target in (
            TaskStatus.PROCESSING,
            TaskStatus.AGGREGATING,
            TaskStatus.SUCCEEDED,
        ):
            set_task_status(db, task, target)
        # Mark the single file succeeded so completed_files=1.
        from app.models.task_video import TaskVideo
        v = db.scalars(__import__("sqlalchemy", fromlist=["select"]).select(TaskVideo).where(TaskVideo.task_id == task.id)).first()
        v.status = FileStatus.SUCCEEDED.value
        v.progress = 100
        task.completed_files = 1
        db.commit()
        tid = task.id

    r = client.get(f"/api/v1/tasks/{tid}/results")
    assert r.status_code == 200
    summary = r.json()["summary"]
    # All event codes present, all zero since no events persisted.
    codes = {row["event_code"] for row in summary}
    assert {"SHOT", "GOAL", "PENALTY", "THROW_IN"}.issubset(codes)
    assert all(row["count"] == 0 for row in summary)
    assert len(summary) == 24  # 6 P0 + 18 P1


def test_export_json_structure(monkeypatch, client, seeded_prompt):
    from app.db.session import SessionLocal
    from app.services.task_service import create_task, set_task_status
    from app.models.enums import TaskStatus
    from app.schemas.task import CreateTaskRequest

    canned = TosPreviewResponse(
        match_id="m1", valid=True,
        files=[PreviewFile(sequence=1, filename="m1_part_001.mp4", uri="tos://b/m1_part_001.mp4", size_bytes=10, format="mp4")],
    )
    monkeypatch.setattr("app.services.task_service.enqueue_task", lambda task_id: None)

    with SessionLocal() as db:
        task, _ = create_task(db, CreateTaskRequest(tos_uri="tos://b/m1/"), list(canned.files))
        # Walk through the state machine: PENDING→PROCESSING→AGGREGATING→SUCCEEDED.
        for target in (
            TaskStatus.PROCESSING,
            TaskStatus.AGGREGATING,
            TaskStatus.SUCCEEDED,
        ):
            set_task_status(db, task, target)
        db.commit()
        tid = task.id

    r = client.get(f"/api/v1/tasks/{tid}/export")
    assert r.status_code == 200
    assert "attachment" in r.headers.get("content-disposition", "")
    payload = r.json()
    assert payload["schema_version"] == "1.0"
    assert payload["task"]["id"] == tid
    assert isinstance(payload["summary"], list)
    assert isinstance(payload["videos"], list)


def test_config_models_returns_list(client):
    # Without ARK_MODEL_OPTIONS set, falls back to a single entry from ARK_MODEL_ID.
    r = client.get("/api/v1/config/models")
    assert r.status_code == 200
    body = r.json()
    assert isinstance(body, list)
    assert len(body) >= 1
    assert {"id", "name"}.issubset(body[0].keys())
    assert body[0]["id"] == "doubao-seed-2-1-pro-260628"


def test_config_models_parses_options(client, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(
        settings,
        "ark_model_options",
        '[{"id":"m-a","name":"模型A"},{"id":"m-b","name":"模型B"}]',
    )
    r = client.get("/api/v1/config/models")
    assert r.status_code == 200
    body = r.json()
    assert [m["id"] for m in body] == ["m-a", "m-b"]
    assert [m["name"] for m in body] == ["模型A", "模型B"]


def test_create_task_with_model_id(monkeypatch, client, seeded_prompt):
    canned = TosPreviewResponse(
        match_id="m1", valid=True,
        files=[PreviewFile(sequence=1, filename="m1_part_001.mp4", uri="tos://b/m1_part_001.mp4", size_bytes=10, format="mp4")],
    )
    monkeypatch.setattr("app.api.tasks.preview_directory", lambda uri: canned)
    monkeypatch.setattr("app.api.tasks.enqueue_task", lambda task_id: None)

    r = client.post(
        "/api/v1/tasks",
        json={
            "tos_uri": "tos://b/m1/",
            "preprocessing": {"mode": "token_budget"},
            "model_id": "custom-model-xyz",
        },
    )
    assert r.status_code == 202
    assert r.json()["model_id"] == "custom-model-xyz"


def _seed_match(monkeypatch, match_id="m9"):
    """Seed a Match in the DB and stub TOS preview + Celery enqueue for analyze tests."""
    import uuid

    from app.db.session import SessionLocal
    from app.models.match import Match

    with SessionLocal() as db:
        match = Match(
            id=uuid.uuid4().hex,
            match_id=match_id,
            bucket="b",
            prefix=f"matches/{match_id}",
            video_count=1,
            total_size_bytes=10,
            status="UPLOADED",
        )
        db.add(match)
        db.commit()
        match_pk = match.id

    canned = TosPreviewResponse(
        match_id=match_id, valid=True,
        files=[PreviewFile(sequence=1, filename=f"{match_id}_part_001.mp4",
                           uri=f"tos://b/matches/{match_id}/{match_id}_part_001.mp4",
                           size_bytes=10, format="mp4")],
    )
    monkeypatch.setattr("app.api.matches.preview_directory", lambda uri: canned)
    monkeypatch.setattr("app.api.matches.enqueue_task", lambda task_id: None)
    return match_pk


def test_analyze_match_persists_model_id(monkeypatch, client, seeded_prompt):
    from app.core.config import settings

    monkeypatch.setattr(
        settings, "ark_model_options",
        '[{"id":"chosen-model-001","name":"M1"}]',
    )
    match_pk = _seed_match(monkeypatch, "m9")

    r = client.post(
        f"/api/v1/matches/{match_pk}/analyze",
        json={"preprocessing_mode": "token_budget", "model_ids": ["chosen-model-001"]},
    )
    assert r.status_code == 202
    body = r.json()
    assert isinstance(body, list) and len(body) == 1
    assert body[0]["model_id"] == "chosen-model-001"
    assert body[0]["match_id"] == "m9"


def test_analyze_match_creates_task_per_model(monkeypatch, client, seeded_prompt):
    from app.core.config import settings

    monkeypatch.setattr(
        settings, "ark_model_options",
        '[{"id":"m-a","name":"A"},{"id":"m-b","name":"B"}]',
    )
    match_pk = _seed_match(monkeypatch, "m10")

    r = client.post(
        f"/api/v1/matches/{match_pk}/analyze",
        json={"preprocessing_mode": "token_budget", "model_ids": ["m-a", "m-b"]},
    )
    assert r.status_code == 202
    body = r.json()
    assert len(body) == 2
    assert sorted(t["model_id"] for t in body) == ["m-a", "m-b"]
    assert all(t["match_id"] == "m10" for t in body)


def test_analyze_match_blocks_second_batch(monkeypatch, client, seeded_prompt):
    from app.core.config import settings

    monkeypatch.setattr(
        settings, "ark_model_options",
        '[{"id":"m-a","name":"A"},{"id":"m-b","name":"B"}]',
    )
    match_pk = _seed_match(monkeypatch, "m11")

    r1 = client.post(
        f"/api/v1/matches/{match_pk}/analyze",
        json={"preprocessing_mode": "token_budget", "model_ids": ["m-a"]},
    )
    assert r1.status_code == 202

    # Second batch while first task is still non-terminal → 409.
    r2 = client.post(
        f"/api/v1/matches/{match_pk}/analyze",
        json={"preprocessing_mode": "token_budget", "model_ids": ["m-b"]},
    )
    assert r2.status_code == 409
    assert r2.json()["code"] == "TASK_ALREADY_RUNNING"


def test_analyze_match_rejects_unknown_model(monkeypatch, client, seeded_prompt):
    from app.core.config import settings

    monkeypatch.setattr(
        settings, "ark_model_options",
        '[{"id":"m-a","name":"A"}]',
    )
    match_pk = _seed_match(monkeypatch, "m12")

    r = client.post(
        f"/api/v1/matches/{match_pk}/analyze",
        json={"preprocessing_mode": "token_budget", "model_ids": ["m-a", "ghost"]},
    )
    assert r.status_code == 400
    assert r.json()["code"] == "UNKNOWN_MODEL"


def test_analyze_match_rejects_empty_models(monkeypatch, client, seeded_prompt):
    match_pk = _seed_match(monkeypatch, "m13")

    r = client.post(
        f"/api/v1/matches/{match_pk}/analyze",
        json={"preprocessing_mode": "token_budget", "model_ids": []},
    )
    assert r.status_code == 400
    assert r.json()["code"] == "NO_MODEL_SELECTED"


def test_delete_match_rejects_active_analysis(monkeypatch, client, seeded_prompt):
    from app.core.config import settings

    monkeypatch.setattr(
        settings, "ark_model_options", '[{"id":"m-a","name":"A"}]',
    )
    match_pk = _seed_match(monkeypatch, "active-delete")
    created = client.post(
        f"/api/v1/matches/{match_pk}/analyze",
        json={"preprocessing_mode": "token_budget", "model_ids": ["m-a"]},
    )
    assert created.status_code == 202

    deleted = client.delete(f"/api/v1/matches/{match_pk}")
    assert deleted.status_code == 409
    assert deleted.json()["code"] == "MATCH_HAS_ACTIVE_TASKS"


def test_delete_task_rejects_running_task(monkeypatch, client, seeded_prompt):
    canned = TosPreviewResponse(
        match_id="m-delete",
        valid=True,
        files=[PreviewFile(sequence=1, filename="m-delete_part_001.mp4",
                           uri="tos://b/m-delete_part_001.mp4", size_bytes=10, format="mp4")],
    )
    monkeypatch.setattr("app.api.tasks.preview_directory", lambda uri: canned)
    monkeypatch.setattr("app.api.tasks.enqueue_task", lambda task_id: None)
    created = client.post("/api/v1/tasks", json={"tos_uri": "tos://b/m-delete/"})

    deleted = client.delete(f"/api/v1/tasks/{created.json()['id']}")
    assert deleted.status_code == 409
    assert deleted.json()["code"] == "TASK_STILL_RUNNING"


def test_retry_cancelled_task_resets_cancelled_files(monkeypatch, client, seeded_prompt):
    from sqlalchemy import select
    from app.db.session import SessionLocal
    from app.models.analysis_task import AnalysisTask
    from app.models.task_video import TaskVideo
    from app.schemas.task import CreateTaskRequest
    from app.services.task_service import create_task

    canned = TosPreviewResponse(
        match_id="m-retry-cancelled",
        valid=True,
        files=[
            PreviewFile(sequence=1, filename="m-retry-cancelled_part_001.mp4",
                        uri="tos://b/one.mp4", size_bytes=10, format="mp4"),
            PreviewFile(sequence=2, filename="m-retry-cancelled_part_002.mp4",
                        uri="tos://b/two.mp4", size_bytes=10, format="mp4"),
        ],
    )
    with SessionLocal() as db:
        task, _ = create_task(
            db,
            CreateTaskRequest(tos_uri="tos://b/m-retry-cancelled/"),
            list(canned.files),
        )
        videos = list(db.scalars(select(TaskVideo).where(TaskVideo.task_id == task.id)))
        videos[0].status = FileStatus.SUCCEEDED.value
        videos[0].progress = 100
        videos[1].status = FileStatus.CANCELLED.value
        videos[1].progress = 45
        task.status = TaskStatus.CANCELLED.value
        task.cancel_requested = True
        db.commit()
        task_id = task.id

    enqueue_calls: list[str] = []
    monkeypatch.setattr("app.api.tasks.enqueue_task", enqueue_calls.append)
    response = client.post(f"/api/v1/tasks/{task_id}/retry")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == TaskStatus.PENDING.value
    assert body["cancel_requested"] is False
    assert [v["status"] for v in body["videos"]] == [
        FileStatus.SUCCEEDED.value,
        FileStatus.PENDING.value,
    ]
    assert enqueue_calls == [task_id]

    with SessionLocal() as db:
        refreshed = db.get(AnalysisTask, task_id)
        assert refreshed is not None and refreshed.cancel_requested is False
