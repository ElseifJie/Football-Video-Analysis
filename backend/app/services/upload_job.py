"""Redis-backed upload job tracking (design: §upload-progress-persistence).

UploadJob is transient state for the Phase B (server-side processing) of an
upload. It lives in a Redis hash with a 24h TTL so it auto-cleans. Once the
upload succeeds, the persistent artifact is the `Match` DB record — the job
is kept only long enough for the frontend to poll the final status.
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime
from typing import Any

from app.core.config import settings
from app.core.logging import get_logger
from app.core.time import utcnow

logger = get_logger(__name__)

_JOB_TTL_SECONDS = 86400  # 24h
_KEY_PREFIX = "fva:upload_job:"

# Progress is size-weighted across phases:
# VALIDATING 0-5, SPLITTING 5-30, TOS_UPLOADING 30-90, DB_WRITING 90-100
PHASE_RANGES = {
    "VALIDATING": (0, 5),
    "SPLITTING": (5, 30),
    "TOS_UPLOADING": (30, 90),
    "DB_WRITING": (90, 100),
}


def _client() -> Any:
    """Lazy Redis client (mirrors health.py:28-30 pattern)."""
    import redis  # type: ignore[import-untyped]

    return redis.Redis.from_url(settings.redis_url, decode_responses=True)


def _now_iso() -> str:
    return utcnow().isoformat()


def _key(upload_id: str) -> str:
    return f"{_KEY_PREFIX}{upload_id}"


def _compute_eta(started_at: str, progress: int) -> int | None:
    """Linear extrapolation: elapsed / progress * (100 - progress)."""
    if progress <= 0 or progress >= 100:
        return None
    try:
        start = datetime.fromisoformat(started_at)
        elapsed = (utcnow() - start).total_seconds()
        return max(0, int(elapsed / progress * (100 - progress)))
    except (ValueError, TypeError):
        return None


def create_upload_job(files: list[dict]) -> str:
    """Create a new upload job in Redis. Returns the upload_id.

    `files` is a list of {"name": str, "size": int}.
    """
    upload_id = uuid.uuid4().hex
    now = _now_iso()
    total_size = sum(f.get("size", 0) for f in files)

    file_entries = [
        {"name": f["name"], "size": f["size"], "status": "PENDING", "progress": 0}
        for f in files
    ]

    fields = {
        "upload_id": upload_id,
        "status": "QUEUED",
        "phase": "VALIDATING",
        "progress": "0",
        "total_files": str(len(files)),
        "completed_files": "0",
        "failed_files": "0",
        "total_size_bytes": str(total_size),
        "started_at": now,
        "updated_at": now,
        "eta_seconds": "",
        "error_code": "",
        "error_message": "",
        "files": json.dumps(file_entries, ensure_ascii=False),
        "match_ids": "[]",
    }
    r = _client()
    r.hset(_key(upload_id), mapping=fields)
    r.expire(_key(upload_id), _JOB_TTL_SECONDS)
    logger.info("create_upload_job id=%s files=%d total_size=%d", upload_id, len(files), total_size)
    return upload_id


def get_upload_job(upload_id: str) -> dict | None:
    """Return the job as a dict, or None if not found."""
    r = _client()
    raw = r.hgetall(_key(upload_id))
    if not raw:
        return None
    return _deserialize(raw)


def update_progress(
    upload_id: str,
    *,
    status: str | None = None,
    phase: str | None = None,
    progress: int | None = None,
    completed_files: int | None = None,
    failed_files: int | None = None,
) -> None:
    """Partial update of job progress. Recomputes ETA on each call."""
    r = _client()
    key = _key(upload_id)
    existing = r.hgetall(key)
    if not existing:
        logger.warning("update_progress: job %s not found", upload_id)
        return

    updates: dict[str, str] = {"updated_at": _now_iso()}
    if status is not None:
        updates["status"] = status
    if phase is not None:
        updates["phase"] = phase
    if progress is not None:
        updates["progress"] = str(max(0, min(100, progress)))
    if completed_files is not None:
        updates["completed_files"] = str(completed_files)
    if failed_files is not None:
        updates["failed_files"] = str(failed_files)

    # Recompute ETA
    progress_val = int(updates.get("progress", existing.get("progress", "0")))
    eta = _compute_eta(existing.get("started_at", ""), progress_val)
    updates["eta_seconds"] = str(eta) if eta is not None else ""

    r.hset(key, mapping=updates)
    r.expire(key, _JOB_TTL_SECONDS)


def set_file_progress(
    upload_id: str, index: int, status: str, progress: int
) -> None:
    """Update a single file's status/progress within the job's files array."""
    r = _client()
    key = _key(upload_id)
    existing = r.hgetall(key)
    if not existing:
        return
    try:
        files = json.loads(existing.get("files", "[]"))
    except (ValueError, TypeError):
        files = []
    if 0 <= index < len(files):
        files[index]["status"] = status
        files[index]["progress"] = max(0, min(100, progress))
        r.hset(key, "files", json.dumps(files, ensure_ascii=False))
        r.hset(key, "updated_at", _now_iso())
        r.expire(key, _JOB_TTL_SECONDS)


def fail_upload_job(upload_id: str, code: str, message: str) -> None:
    """Mark the job as FAILED with error details."""
    r = _client()
    key = _key(upload_id)
    r.hset(
        key,
        mapping={
            "status": "FAILED",
            "error_code": code,
            "error_message": message,
            "updated_at": _now_iso(),
            "progress": str(int(r.hget(key, "progress") or 0)),
        },
    )
    r.expire(key, _JOB_TTL_SECONDS)
    logger.warning("fail_upload_job id=%s code=%s msg=%s", upload_id, code, message[:200])


def succeed_upload_job(upload_id: str, match_ids: list[str]) -> None:
    """Mark the job as SUCCEEDED and store resulting match_ids."""
    r = _client()
    key = _key(upload_id)
    r.hset(
        key,
        mapping={
            "status": "SUCCEEDED",
            "progress": "100",
            "phase": "DONE",
            "match_ids": json.dumps(match_ids),
            "eta_seconds": "0",
            "completed_files": r.hget(key, "total_files") or "0",
            "updated_at": _now_iso(),
        },
    )
    r.expire(key, _JOB_TTL_SECONDS)
    logger.info("succeed_upload_job id=%s match_ids=%s", upload_id, match_ids)


def _deserialize(raw: dict[str, str]) -> dict[str, Any]:
    """Convert a Redis HGETALL dict (all strings) into typed Python dict."""
    def _int(v: str, default: int = 0) -> int:
        try:
            return int(v)
        except (ValueError, TypeError):
            return default

    def _list(v: str) -> list:
        try:
            return json.loads(v) if v else []
        except (ValueError, TypeError):
            return []

    def _opt_str(v: str) -> str | None:
        return v if v else None

    return {
        "upload_id": raw.get("upload_id", ""),
        "status": raw.get("status", "QUEUED"),
        "phase": raw.get("phase", "VALIDATING"),
        "progress": _int(raw.get("progress", "0")),
        "total_files": _int(raw.get("total_files", "0")),
        "completed_files": _int(raw.get("completed_files", "0")),
        "failed_files": _int(raw.get("failed_files", "0")),
        "total_size_bytes": _int(raw.get("total_size_bytes", "0")),
        "started_at": _opt_str(raw.get("started_at", "")),
        "updated_at": _opt_str(raw.get("updated_at", "")),
        "eta_seconds": _int(raw.get("eta_seconds", "")) if raw.get("eta_seconds") else None,
        "error_code": _opt_str(raw.get("error_code", "")),
        "error_message": _opt_str(raw.get("error_message", "")),
        "files": _list(raw.get("files", "[]")),
        "match_ids": _list(raw.get("match_ids", "[]")),
    }
