"""Video upload service: receive, rename, split, and upload to TOS.

Handles:
- File format validation (mp4/avi)
- Auto-derived match_id from uploaded filename (no user input)
- Automatic renaming to {match_id}_part_{NNN}.{ext}
- Large file splitting via FFmpeg (>1.8GB)
- Upload to TOS under matches/{match_id}/ (one TOS subfolder per video file)
- DB persistence of Match + MatchVideo records
- TOS cleanup on partial failure (data integrity)
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import uuid
from dataclasses import dataclass
from typing import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import UnsupportedVideoFormatError, UploadFailedError
from app.core.logging import get_logger
from app.models.match import Match
from app.models.match_video import MatchVideo
from app.services.video.filename import VIDEO_EXTENSIONS
from app.services.video.transcode import probe_duration_ms

logger = get_logger(__name__)

# Type for progress callback: (phase_name, progress_pct 0-100)
ProgressCb = Callable[[str, int], None]

# Progress range allocation per phase (size-weighted across files)
# VALIDATING 0-5, SPLITTING 5-30, TOS_UPLOADING 30-90, DB_WRITING 90-100
PHASE_VALIDATING = "VALIDATING"
PHASE_SPLITTING = "SPLITTING"
PHASE_TOS_UPLOADING = "TOS_UPLOADING"
PHASE_DB_WRITING = "DB_WRITING"

# 1.8GB - leave buffer below the 2GB TOS Files API limit
SPLIT_THRESHOLD_BYTES = int(1.8 * 1024 * 1024 * 1024)

# Sanitization limits for derived match_id / TOS subfolder name.
_MAX_MATCH_ID_LEN = 100
# Allow alphanumerics, underscore, dash, dot. Everything else -> '_'.
_SANITIZE_RE = re.compile(r"[^A-Za-z0-9._-]+")
# Strip leading dots to avoid hidden-folder style keys.
_LEADING_DOT_RE = re.compile(r"^\.+")


def sanitize_match_id(filename: str) -> str:
    """Derive a stable match_id (and TOS subfolder name) from an uploaded filename.

    Steps:
    1. Strip directory components (defensive; upload API shouldn't send paths).
    2. Drop the extension.
    3. Replace any non [A-Za-z0-9._-] run with a single '_'.
    4. Strip leading dots.
    5. Truncate to _MAX_MATCH_ID_LEN.
    6. Reject empty result.

    The output must remain compatible with the filename regex
    ``^(?P<match_id>.+)_part_(?P<sequence>\\d{3,})\\.(?P<extension>mp4|avi)$``:
    we never introduce '_part_' into the sanitized name, so the regex can
    still unambiguously extract match_id from the resulting
    ``{match_id}_part_NNN.ext`` object key.
    """
    base = os.path.basename(filename or "")
    if "." in base:
        base = base.rsplit(".", 1)[0]
    cleaned = _SANITIZE_RE.sub("_", base)
    cleaned = _LEADING_DOT_RE.sub("", cleaned)
    cleaned = cleaned.strip("._-")
    if not cleaned:
        raise UnsupportedVideoFormatError(
            f"filename {filename!r} yields empty match_id after sanitization"
        )
    if "_part_" in cleaned:
        # Avoid colliding with the suffix the regex expects to split on.
        cleaned = cleaned.replace("_part_", "_p_")
    return cleaned[:_MAX_MATCH_ID_LEN]


def ensure_unique_match_id(db: Session, base: str) -> str:
    """Return a match_id not yet present in DB.

    If `base` is unused, returns it as-is. Otherwise appends a short
    8-char hex suffix (e.g. ``foo_a3b2c1d0``) until unique.
    """
    candidate = base
    while True:
        exists = db.scalar(
            select(Match.id).where(Match.match_id == candidate).limit(1)
        )
        if not exists:
            return candidate
        suffix = uuid.uuid4().hex[:8]
        candidate = f"{base}_{suffix}"[:_MAX_MATCH_ID_LEN]


@dataclass
class ProcessedFile:
    """A file ready for TOS upload (after potential splitting)."""
    filename: str          # renamed: {match_id}_part_{NNN}.{ext}
    original_filename: str # original uploaded name (or source if split)
    local_path: str
    size_bytes: int
    format: str
    duration_ms: int | None
    sequence: int


def validate_video_format(filename: str) -> str:
    """Return lowercased extension if valid, raise otherwise."""
    name = filename.lower()
    for ext in VIDEO_EXTENSIONS:
        if name.endswith("." + ext):
            return ext
    raise UnsupportedVideoFormatError(
        f"unsupported file format: {filename}. Only {', '.join(VIDEO_EXTENSIONS)} are allowed."
    )


def split_large_video(
    local_path: str,
    ext: str,
) -> list[tuple[str, str, int]]:
    """Split a large video file into segments under SPLIT_THRESHOLD_BYTES.

    Returns list of (segment_path, original_filename, segment_size).
    Uses FFmpeg segment muxer with stream copy (no re-encoding) for MP4,
    or transcodes for AVI.
    """
    if not shutil.which("ffmpeg"):
        raise UploadFailedError("ffmpeg binary not found, cannot split large file")

    file_size = os.path.getsize(local_path)
    if file_size <= SPLIT_THRESHOLD_BYTES:
        return []

    # Probe duration to calculate segment duration.
    duration_ms = probe_duration_ms(local_path)
    if duration_ms is None or duration_ms <= 0:
        raise UploadFailedError(
            f"cannot probe duration of {local_path}, required for splitting"
        )

    num_segments = max(2, -(-file_size // SPLIT_THRESHOLD_BYTES))  # ceil division
    segment_duration = max(1, duration_ms // num_segments / 1000)  # seconds

    tmp_dir = tempfile.mkdtemp(prefix="fva_split_")
    pattern = os.path.join(tmp_dir, f"segment_%03d.{ext}")

    if ext == "mp4":
        # Stream copy for MP4 (fast, no quality loss)
        cmd = [
            "ffmpeg", "-y", "-i", local_path,
            "-f", "segment",
            "-segment_time", str(segment_duration),
            "-reset_timestamps", "1",
            "-c", "copy",
            "-movflags", "+faststart",
            pattern,
        ]
    else:
        # Transcode AVI to MP4 segments
        mp4_pattern = os.path.join(tmp_dir, "segment_%03d.mp4")
        cmd = [
            "ffmpeg", "-y", "-i", local_path,
            "-f", "segment",
            "-segment_time", str(segment_duration),
            "-reset_timestamps", "1",
            "-c:v", "libx264", "-preset", "medium", "-crf", "20",
            "-c:a", "aac",
            "-movflags", "+faststart",
            mp4_pattern,
        ]
        pattern = mp4_pattern
        ext = "mp4"

    result = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise UploadFailedError(
            f"ffmpeg split failed (code {result.returncode}): {result.stderr[-1000:]}"
        )

    segments = []
    seg_files = sorted(
        f for f in os.listdir(tmp_dir)
        if f.startswith("segment_") and f.endswith(f".{ext}")
    )
    for _, seg_name in enumerate(seg_files):
        seg_path = os.path.join(tmp_dir, seg_name)
        seg_size = os.path.getsize(seg_path)
        segments.append((seg_path, os.path.basename(local_path), seg_size))

    if not segments:
        raise UploadFailedError("ffmpeg produced no segments")

    logger.info(
        "split_large_video original=%s segments=%d sizes=%s",
        local_path,
        len(segments),
        [s[2] for s in segments],
    )
    return segments


def process_uploaded_files(
    files: list[tuple[str, str, int]],  # (filename, temp_path, size)
    match_id: str,
) -> list[ProcessedFile]:
    """Process uploaded files: validate, rename, split if needed.

    Returns ordered list of ProcessedFile ready for TOS upload.
    """
    results: list[ProcessedFile] = []
    sequence = 1

    for original_filename, temp_path, size_bytes in files:
        ext = validate_video_format(original_filename)

        if size_bytes > SPLIT_THRESHOLD_BYTES:
            # Split large file
            segments = split_large_video(temp_path, ext)
            if segments:
                for seg_path, _, seg_size in segments:
                    seg_ext = seg_path.rsplit(".", 1)[-1].lower()
                    filename = f"{match_id}_part_{sequence:03d}.{seg_ext}"
                    duration = probe_duration_ms(seg_path)
                    results.append(ProcessedFile(
                        filename=filename,
                        original_filename=original_filename,
                        local_path=seg_path,
                        size_bytes=seg_size,
                        format=seg_ext,
                        duration_ms=duration,
                        sequence=sequence,
                    ))
                    sequence += 1
            else:
                # Split returned empty (shouldn't happen, but handle gracefully)
                filename = f"{match_id}_part_{sequence:03d}.{ext}"
                duration = probe_duration_ms(temp_path)
                results.append(ProcessedFile(
                    filename=filename,
                    original_filename=original_filename,
                    local_path=temp_path,
                    size_bytes=size_bytes,
                    format=ext,
                    duration_ms=duration,
                    sequence=sequence,
                ))
                sequence += 1
        else:
            # Normal file, no splitting needed
            filename = f"{match_id}_part_{sequence:03d}.{ext}"
            duration = probe_duration_ms(temp_path)
            results.append(ProcessedFile(
                filename=filename,
                original_filename=original_filename,
                local_path=temp_path,
                size_bytes=size_bytes,
                format=ext,
                duration_ms=duration,
                sequence=sequence,
            ))
            sequence += 1

    return results


def _build_upload_prefix(match_id: str) -> str:
    """Build TOS prefix for uploaded match videos, honoring tos_prefix config."""
    base = f"matches/{match_id}"
    upload_prefix = settings.tos_prefix.strip()
    if not upload_prefix:
        return base
    if not upload_prefix.endswith("/"):
        upload_prefix += "/"
    return f"{upload_prefix}{base}"


def upload_to_tos(
    processed_files: list[ProcessedFile],
    match_id: str,
    bucket: str,
    progress_cb: ProgressCb | None = None,
    base_offset: float = 0,
    file_span: float = 100,
) -> tuple[list[MatchVideo], list[str]]:
    """Upload processed files to TOS.

    Returns (videos, uploaded_object_keys). The caller MUST use the key list
    to roll back TOS state if the surrounding transaction fails, so we never
    leave orphaned objects behind.

    Temp files are removed after each upload attempt (success or failure),
    so the caller does not need to clean them up.

    If ``progress_cb`` is provided, reports TOS_UPLOADING phase progress
    scaled into the [base_offset+30%, base_offset+90%] range of this file's
    span (size-weighted across segments).
    """
    from app.services.tos.client import TosStorageClient

    client = TosStorageClient()
    prefix = _build_upload_prefix(match_id)
    videos: list[MatchVideo] = []
    uploaded_keys: list[str] = []

    total_seg_size = sum(pf.size_bytes for pf in processed_files) or 1
    # TOS upload occupies 30%-90% of the file's span
    tos_start = base_offset + 0.30 * file_span
    tos_span = 0.60 * file_span  # 90% - 30% = 60%
    cumulative_seg_size = 0
    current_filename = "<unknown>"

    try:
        for pf in processed_files:
            current_filename = pf.filename
            object_key = f"{prefix}/{pf.filename}"
            client.put_object_from_file(bucket, object_key, pf.local_path)
            uploaded_keys.append(object_key)
            videos.append(MatchVideo(
                id=uuid.uuid4().hex,
                sequence=pf.sequence,
                filename=pf.filename,
                original_filename=pf.original_filename,
                object_key=object_key,
                size_bytes=pf.size_bytes,
                format=pf.format,
                duration_ms=pf.duration_ms,
            ))

            cumulative_seg_size += pf.size_bytes
            if progress_cb:
                seg_pct = cumulative_seg_size / total_seg_size
                progress_cb(PHASE_TOS_UPLOADING, int(tos_start + seg_pct * tos_span))
    except Exception as e:
        # Keys uploaded by the current call are not visible to the outer
        # transaction until this function returns, so compensate here.
        _cleanup_tos_objects(bucket, uploaded_keys)
        raise UploadFailedError(
            f"failed to upload {current_filename} to TOS: {e}"
        ) from e
    finally:
        for pf in processed_files:
            try:
                os.remove(pf.local_path)
            except OSError:
                pass

    return videos, uploaded_keys


def _cleanup_tos_objects(bucket: str, keys: list[str]) -> None:
    """Best-effort delete of TOS objects after a failed transaction."""
    if not keys:
        return
    from app.services.tos.client import TosStorageClient

    client = TosStorageClient()
    for key in keys:
        try:
            client.delete_object(bucket, key)
        except Exception as e:  # noqa: BLE001 - best effort
            logger.warning("cleanup_tos_object failed key=%s err=%s", key, e)


def _create_one_match(
    db: Session,
    original_filename: str,
    temp_path: str,
    size_bytes: int,
    bucket: str,
    file_index: int = 0,
    total_files: int = 1,
    total_size: int = 0,
    progress_cb: ProgressCb | None = None,
) -> tuple[Match, list[MatchVideo], list[str]]:
    """Process + upload + persist a single file as its own Match.

    Does NOT rollback or cleanup on failure - the caller is responsible for
    tracking `uploaded_keys` and rolling back / cleaning up TOS state.

    Returns (match, videos, uploaded_keys).
    """
    # Size-weighted progress range for this file within the overall batch.
    # VALIDATING 0-5, SPLITTING 5-30, TOS_UPLOADING 30-90, DB_WRITING 90-100
    file_weight = (size_bytes / total_size) if total_size > 0 else (1 / total_files)
    # Base offset = accumulated weight of prior files, scaled to 0-100
    base_offset = file_index * file_weight * 100 if total_files > 1 else 0
    file_span = file_weight * 100  # how much of 0-100 this file occupies

    if progress_cb:
        progress_cb(PHASE_VALIDATING, int(base_offset + 0.02 * file_span))

    base_id = sanitize_match_id(original_filename)
    match_id = ensure_unique_match_id(db, base_id)
    prefix = _build_upload_prefix(match_id)

    processed = process_uploaded_files(
        [(original_filename, temp_path, size_bytes)], match_id
    )
    if not processed:
        raise UploadFailedError("no valid video files to upload")

    # SPLITTING phase done (process_uploaded_files does FFmpeg split if needed)
    if progress_cb:
        progress_cb(PHASE_SPLITTING, int(base_offset + 0.30 * file_span))

    videos, uploaded_keys = upload_to_tos(
        processed, match_id, bucket,
        progress_cb=progress_cb,
        base_offset=base_offset,
        file_span=file_span,
    )

    # DB_WRITING phase
    if progress_cb:
        progress_cb(PHASE_DB_WRITING, int(base_offset + 0.90 * file_span))

    match = Match(
        id=uuid.uuid4().hex,
        match_id=match_id,
        bucket=bucket,
        prefix=prefix,
        video_count=len(videos),
        total_size_bytes=sum(v.size_bytes for v in videos),
        status="UPLOADED",
    )
    db.add(match)
    for video in videos:
        video.match_id = match.id
        db.add(video)
    db.flush()

    # This file is done — mark completion of its span
    if progress_cb:
        progress_cb(PHASE_DB_WRITING, int(base_offset + file_span))

    logger.info(
        "create_match_from_upload match_id=%s match_pk=%s videos=%d total_size=%d",
        match_id,
        match.id,
        len(videos),
        match.total_size_bytes,
    )
    return match, videos, uploaded_keys


def create_matches_from_upload(
    db: Session,
    files: list[tuple[str, str, int]],  # (filename, temp_path, size)
    progress_cb: ProgressCb | None = None,
) -> list[tuple[Match, list[MatchVideo]]]:
    """Upload N video files. Each file becomes its own Match with its own
    TOS subfolder named after the (sanitized) video filename.

    Transactional: if any file fails, ALL matches created so far in this
    call are rolled back and their already-uploaded TOS objects are
    deleted, so neither the DB nor TOS retains partial state.

    Each uploaded video is split if its size exceeds SPLIT_THRESHOLD_BYTES;
    the resulting segments follow ``{match_id}_part_NNN.{ext}`` naming and
    land under ``matches/{match_id}/``.

    If ``progress_cb`` is provided, it is called with (phase, progress_pct)
    at each processing phase boundary. Progress is size-weighted across files.
    """
    bucket = settings.tos_bucket
    if not bucket:
        raise UploadFailedError(
            "TOS_BUCKET is not configured. Set it in .env to enable uploads."
        )

    total_size = sum(f[2] for f in files) or 1
    total_files = len(files)

    if progress_cb:
        progress_cb(PHASE_VALIDATING, 0)

    results: list[tuple[Match, list[MatchVideo]]] = []
    all_uploaded_keys: list[str] = []
    try:
        for i, (original_filename, temp_path, size_bytes) in enumerate(files):
            match, videos, keys = _create_one_match(
                db, original_filename, temp_path, size_bytes, bucket,
                file_index=i,
                total_files=total_files,
                total_size=total_size,
                progress_cb=progress_cb,
            )
            all_uploaded_keys.extend(keys)
            results.append((match, videos))
        if progress_cb:
            progress_cb(PHASE_DB_WRITING, 100)
        return results
    except Exception:
        db.rollback()
        _cleanup_tos_objects(bucket, all_uploaded_keys)
        raise


def create_match_from_upload(
    db: Session,
    files: list[tuple[str, str, int]],  # (filename, temp_path, size)
) -> tuple[Match, list[MatchVideo]]:
    """Single-file convenience wrapper around create_matches_from_upload.

    Returns (match, videos). Does NOT commit - caller is responsible.
    """
    if len(files) != 1:
        raise ValueError(
            f"create_match_from_upload expects exactly one file, got {len(files)}"
        )
    return create_matches_from_upload(db, files)[0]
