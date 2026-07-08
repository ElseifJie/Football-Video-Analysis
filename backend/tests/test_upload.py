"""Tests for the multi-file video upload pipeline.

Validates the user-facing contract:
- match_id auto-derived from filename (no user input)
- each file → its own Match + TOS subfolder
- segments follow {match_id}_part_NNN.ext under matches/{match_id}/
- TOS cleanup on partial failure (no orphaned objects)

The upload API is asynchronous (POST returns 202 + upload_id; Celery processes
in the background). API-level tests assert the 202 contract; service-level
tests call ``create_matches_from_upload`` directly to validate match creation,
sanitization, collision handling, and TOS rollback.
"""
from __future__ import annotations

import io
import os
import tempfile

from app.services.tos.client import TosStorageClient
from tests.fakes import FakeTosClient


def _patch_tos(monkeypatch, fake: FakeTosClient) -> None:
    """Inject the fake TOS client into the upload service path."""
    monkeypatch.setattr(
        "app.services.tos.client.TosStorageClient",
        lambda *a, **kw: TosStorageClient(client=fake),
    )


def _mp4_bytes(size: int = 1024) -> bytes:
    return b"MP4FAKE" + b"\0" * (size - 7)


def _make_temp_file(data: bytes) -> tuple[str, str, int]:
    """Create a temp file with the given data; return (name, path, size)."""
    fd, path = tempfile.mkstemp(suffix=".mp4")
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    return os.path.basename(path), path, len(data)


def test_upload_api_returns_202_with_upload_id(monkeypatch, client, db):
    """POST /matches/upload returns 202 + upload_id (async processing)."""
    fake = FakeTosClient()
    _patch_tos(monkeypatch, fake)
    from app.core.config import settings
    monkeypatch.setattr(settings, "tos_bucket", "up-bucket")
    monkeypatch.setattr(settings, "tos_prefix", "")

    # Stub Celery delay so the task isn't actually enqueued.
    monkeypatch.setattr(
        "app.tasks.upload_task.process_upload_job.delay",
        lambda *a, **kw: None,
    )
    # The API contract test must not depend on a locally running Redis.
    monkeypatch.setattr(
        "app.api.matches.create_upload_job",
        lambda files: "test-upload-id",
    )

    files = [
        ("files", ("Liverpool_vs_Chelsea.mp4", io.BytesIO(_mp4_bytes()), "video/mp4")),
    ]
    r = client.post("/api/v1/matches/upload", files=files)

    assert r.status_code == 202, r.text
    body = r.json()
    assert "upload_id" in body
    assert body["upload_id"] == "test-upload-id"
    assert body["status"] == "QUEUED"


def test_upload_creates_one_match_per_file(monkeypatch, db):
    """Two files uploaded → two Matches, two TOS subfolders."""
    fake = FakeTosClient()
    _patch_tos(monkeypatch, fake)

    from app.core.config import settings
    monkeypatch.setattr(settings, "tos_bucket", "up-bucket")
    monkeypatch.setattr(settings, "tos_prefix", "")

    from app.services.upload_service import create_matches_from_upload

    f1 = _make_temp_file(_mp4_bytes())
    f2 = _make_temp_file(_mp4_bytes())
    try:
        results = create_matches_from_upload(db, [f1, f2])
        db.commit()

        assert len(results) == 2
        match_ids = sorted(m.match_id for m, _ in results)
        assert match_ids == sorted([
            os.path.basename(f1[0]).rsplit(".", 1)[0],
            os.path.basename(f2[0]).rsplit(".", 1)[0],
        ])

        for match, videos in results:
            assert match.prefix == f"matches/{match.match_id}"
            assert match.bucket == "up-bucket"
            assert match.video_count == 1
            v = videos[0]
            assert v.filename == f"{match.match_id}_part_001.mp4"
            assert v.object_key == f"matches/{match.match_id}/{match.match_id}_part_001.mp4"

        assert sorted(fake.puts) == [
            ("up-bucket", f"matches/{match_ids[0]}/{match_ids[0]}_part_001.mp4"),
            ("up-bucket", f"matches/{match_ids[1]}/{match_ids[1]}_part_001.mp4"),
        ]
    finally:
        for _, path, _ in [f1, f2]:
            if os.path.exists(path):
                os.remove(path)


def test_upload_sanitizes_filename(monkeypatch, db):
    """Spaces and dots are folded into a clean match_id / TOS prefix."""
    fake = FakeTosClient()
    _patch_tos(monkeypatch, fake)
    from app.core.config import settings
    monkeypatch.setattr(settings, "tos_bucket", "b")
    monkeypatch.setattr(settings, "tos_prefix", "")

    from app.services.upload_service import create_matches_from_upload

    temp = _make_temp_file(_mp4_bytes())
    temp = ("Game Final Round 2026.mp4", temp[1], temp[2])
    try:
        results = create_matches_from_upload(db, [temp])
        db.commit()
        m, videos = results[0]
        assert m.match_id == "Game_Final_Round_2026"
        assert videos[0].filename == "Game_Final_Round_2026_part_001.mp4"
    finally:
        if os.path.exists(temp[1]):
            os.remove(temp[1])


def test_upload_collisions_get_uuid_suffix(monkeypatch, db):
    """Uploading the same filename twice yields two distinct matches."""
    fake = FakeTosClient()
    _patch_tos(monkeypatch, fake)
    from app.core.config import settings
    monkeypatch.setattr(settings, "tos_bucket", "b")
    monkeypatch.setattr(settings, "tos_prefix", "")

    from app.services.upload_service import create_matches_from_upload

    f1 = _make_temp_file(_mp4_bytes())
    f2 = _make_temp_file(_mp4_bytes())
    # Use the same filename for both to trigger collision.
    f1 = ("replay.mp4", f1[1], f1[2])
    f2 = ("replay.mp4", f2[1], f2[2])
    try:
        results = create_matches_from_upload(db, [f1, f2])
        db.commit()
        m1, _ = results[0]
        m2, _ = results[1]
        assert m1.match_id == "replay"
        assert m2.match_id.startswith("replay_")
        assert len(m2.match_id) > len("replay")
        assert m1.prefix != m2.prefix
    finally:
        for _, path, _ in [f1, f2]:
            if os.path.exists(path):
                os.remove(path)


def test_upload_failure_rolls_back_tos_and_db(monkeypatch, db):
    """If the second file's TOS put fails, the first file's TOS objects
    are deleted and no Match rows remain in the DB.
    """
    fake = FakeTosClient()
    _patch_tos(monkeypatch, fake)
    original_put = fake.put_object_from_file
    call_count = {"n": 0}

    def flaky_put(bucket, key, local_path):
        call_count["n"] += 1
        if call_count["n"] == 2:
            raise RuntimeError("simulated TOS failure on second file")
        return original_put(bucket, key, local_path)

    fake.put_object_from_file = flaky_put

    from app.core.config import settings
    monkeypatch.setattr(settings, "tos_bucket", "b")
    monkeypatch.setattr(settings, "tos_prefix", "")

    from app.services.upload_service import create_matches_from_upload
    from app.core.errors import UploadFailedError

    f1 = _make_temp_file(_mp4_bytes())
    f2 = _make_temp_file(_mp4_bytes())
    f1 = ("first.mp4", f1[1], f1[2])
    f2 = ("second.mp4", f2[1], f2[2])
    try:
        try:
            create_matches_from_upload(db, [f1, f2])
            assert False, "expected UploadFailedError"
        except UploadFailedError:
            pass

        # First file's object should have been cleaned up.
        assert fake.deletes, "expected TOS cleanup after partial failure"
        assert ("b", "matches/first/first_part_001.mp4") in fake.deletes

        # No Match rows should be persisted.
        from app.models.match import Match
        from app.models.match_video import MatchVideo
        assert db.query(Match).count() == 0
        assert db.query(MatchVideo).count() == 0
    finally:
        for _, path, _ in [f1, f2]:
            if os.path.exists(path):
                os.remove(path)


def test_upload_rejects_unsupported_format(monkeypatch, client, db):
    fake = FakeTosClient()
    _patch_tos(monkeypatch, fake)
    from app.core.config import settings
    monkeypatch.setattr(settings, "tos_bucket", "b")
    monkeypatch.setattr(settings, "tos_prefix", "")

    r = client.post(
        "/api/v1/matches/upload",
        files=[("files", ("clip.mov", io.BytesIO(b"x"), "video/quicktime"))],
    )
    assert r.status_code == 400
    assert r.json()["code"] == "UNSUPPORTED_VIDEO_FORMAT"
    assert fake.puts == []


def test_upload_api_rejects_file_over_configured_limit(monkeypatch, client):
    from app.core.config import settings

    monkeypatch.setattr(settings, "upload_max_file_size_bytes", 4)
    monkeypatch.setattr(settings, "upload_max_total_size_bytes", 10_000)
    r = client.post(
        "/api/v1/matches/upload",
        files=[("files", ("large.mp4", io.BytesIO(b"12345"), "video/mp4"))],
    )

    assert r.status_code == 413
    assert r.json()["code"] == "UPLOAD_TOO_LARGE"


def test_upload_api_rejects_too_many_files(monkeypatch, client):
    from app.core.config import settings

    monkeypatch.setattr(settings, "upload_max_file_count", 1)
    r = client.post(
        "/api/v1/matches/upload",
        files=[
            ("files", ("one.mp4", io.BytesIO(b"1"), "video/mp4")),
            ("files", ("two.mp4", io.BytesIO(b"2"), "video/mp4")),
        ],
    )

    assert r.status_code == 413
    assert r.json()["code"] == "UPLOAD_TOO_LARGE"


def test_upload_api_rejects_oversized_request_before_parsing(monkeypatch, client):
    from app.core.config import settings

    monkeypatch.setattr(settings, "upload_max_total_size_bytes", 4)
    monkeypatch.setattr(settings, "upload_max_file_size_bytes", 100)
    r = client.post(
        "/api/v1/matches/upload",
        files=[("files", ("batch.mp4", io.BytesIO(b"12345"), "video/mp4"))],
    )

    assert r.status_code == 413
    assert r.json()["code"] == "UPLOAD_TOO_LARGE"


def test_segment_upload_failure_cleans_objects_from_same_call(monkeypatch):
    """A later segment failure must clean earlier segments uploaded by the same call."""
    fake = FakeTosClient()
    _patch_tos(monkeypatch, fake)
    from app.core.config import settings
    monkeypatch.setattr(settings, "tos_prefix", "")
    original_put = fake.put_object_from_file
    calls = {"count": 0}

    def fail_second_put(bucket, key, local_path):
        calls["count"] += 1
        if calls["count"] == 2:
            raise RuntimeError("second segment failed")
        return original_put(bucket, key, local_path)

    fake.put_object_from_file = fail_second_put

    from app.core.errors import UploadFailedError
    from app.services.upload_service import ProcessedFile, upload_to_tos

    first = _make_temp_file(_mp4_bytes())
    second = _make_temp_file(_mp4_bytes())
    processed = [
        ProcessedFile("m_part_001.mp4", "m.mp4", first[1], first[2], "mp4", None, 1),
        ProcessedFile("m_part_002.mp4", "m.mp4", second[1], second[2], "mp4", None, 2),
    ]

    try:
        upload_to_tos(processed, "m", "b")
        assert False, "expected UploadFailedError"
    except UploadFailedError:
        pass

    assert ("b", "matches/m/m_part_001.mp4") in fake.deletes
    assert ("b", "matches/m/m_part_001.mp4") not in fake.objects
