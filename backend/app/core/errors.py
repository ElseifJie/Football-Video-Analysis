"""Stable error codes and exception hierarchy.

Error codes are returned to the API client verbatim; messages are user-facing
summaries. Internal stack traces stay in server logs only.
"""
from __future__ import annotations

from typing import Any


class ErrorCode:
    """Stable string codes returned to API clients for programmatic handling."""

    INVALID_TOS_URI = "INVALID_TOS_URI"
    TOS_ACCESS_DENIED = "TOS_ACCESS_DENIED"
    TOS_DIRECTORY_EMPTY = "TOS_DIRECTORY_EMPTY"
    INVALID_VIDEO_FILENAME = "INVALID_VIDEO_FILENAME"
    VIDEO_SEQUENCE_GAP = "VIDEO_SEQUENCE_GAP"
    DUPLICATE_SEQUENCE = "DUPLICATE_SEQUENCE"
    UNSUPPORTED_VIDEO_FORMAT = "UNSUPPORTED_VIDEO_FORMAT"
    VIDEO_FILE_TOO_LARGE = "VIDEO_FILE_TOO_LARGE"
    TRANSCODE_FAILED = "TRANSCODE_FAILED"
    ARK_FILE_REGISTRATION_FAILED = "ARK_FILE_REGISTRATION_FAILED"
    ARK_FILE_PROCESSING_FAILED = "ARK_FILE_PROCESSING_FAILED"
    ARK_RATE_LIMITED = "ARK_RATE_LIMITED"
    ARK_MODEL_NOT_AVAILABLE = "ARK_MODEL_NOT_AVAILABLE"
    MODEL_OUTPUT_INVALID = "MODEL_OUTPUT_INVALID"
    TASK_CANCELLED = "TASK_CANCELLED"
    TASK_NOT_FOUND = "TASK_NOT_FOUND"
    PROMPT_VERSION_CONFLICT = "PROMPT_VERSION_CONFLICT"
    PROMPT_NOT_FOUND = "PROMPT_NOT_FOUND"
    MATCH_NOT_FOUND = "MATCH_NOT_FOUND"
    MATCH_HAS_ACTIVE_TASKS = "MATCH_HAS_ACTIVE_TASKS"
    TASK_NOT_RETRYABLE = "TASK_NOT_RETRYABLE"
    TASK_STILL_RUNNING = "TASK_STILL_RUNNING"
    UPLOAD_FAILED = "UPLOAD_FAILED"
    UPLOAD_TOO_LARGE = "UPLOAD_TOO_LARGE"
    INTERNAL_ERROR = "INTERNAL_ERROR"


# Errors that should NOT be retried automatically.
NO_RETRY_CODES = {
    ErrorCode.INVALID_TOS_URI,
    ErrorCode.TOS_ACCESS_DENIED,
    ErrorCode.INVALID_VIDEO_FILENAME,
    ErrorCode.VIDEO_SEQUENCE_GAP,
    ErrorCode.DUPLICATE_SEQUENCE,
    ErrorCode.UNSUPPORTED_VIDEO_FORMAT,
    ErrorCode.VIDEO_FILE_TOO_LARGE,
    ErrorCode.ARK_MODEL_NOT_AVAILABLE,
    ErrorCode.MODEL_OUTPUT_INVALID,
    ErrorCode.PROMPT_VERSION_CONFLICT,
}


class AppError(Exception):
    """Base application error carrying a stable code."""

    code: str = ErrorCode.INTERNAL_ERROR
    http_status: int = 500

    def __init__(self, message: str = "", *, code: str | None = None, http_status: int | None = None, details: Any = None):
        super().__init__(message or self.code)
        self.message = message or self.code
        if code:
            self.code = code
        if http_status:
            self.http_status = http_status
        self.details = details

    @property
    def retryable(self) -> bool:
        return self.code not in NO_RETRY_CODES

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, "details": self.details}


class InvalidTosUriError(AppError):
    """TOS URI is malformed or references a non-existent bucket/path."""

    code = ErrorCode.INVALID_TOS_URI
    http_status = 400


class TosAccessDeniedError(AppError):
    """TOS access denied (wrong credentials or insufficient permissions)."""

    code = ErrorCode.TOS_ACCESS_DENIED
    http_status = 403


class TosDirectoryEmptyError(AppError):
    """TOS prefix exists but contains no video files."""

    code = ErrorCode.TOS_DIRECTORY_EMPTY
    http_status = 400


class InvalidVideoFilenameError(AppError):
    """Video filename does not match the expected {match_id}_part_NNN.ext pattern."""

    code = ErrorCode.INVALID_VIDEO_FILENAME
    http_status = 400


class VideoSequenceGapError(AppError):
    """Video sequence numbers have a gap (e.g. part_001, part_003)."""

    code = ErrorCode.VIDEO_SEQUENCE_GAP
    http_status = 400


class DuplicateSequenceError(AppError):
    """Two videos share the same sequence number within one match."""

    code = ErrorCode.DUPLICATE_SEQUENCE
    http_status = 400


class UnsupportedVideoFormatError(AppError):
    """File extension is not in the allowed set (mp4, avi)."""

    code = ErrorCode.UNSUPPORTED_VIDEO_FORMAT
    http_status = 400


class VideoFileTooLargeError(AppError):
    """Single file exceeds the maximum allowed size after splitting."""

    code = ErrorCode.VIDEO_FILE_TOO_LARGE
    http_status = 400


class TranscodeFailedError(AppError):
    """FFmpeg transcoding (AVI→MP4) failed."""

    code = ErrorCode.TRANSCODE_FAILED
    http_status = 500


class ArkFileRegistrationFailedError(AppError):
    """Ark Files API rejected the file registration request."""

    code = ErrorCode.ARK_FILE_REGISTRATION_FAILED
    http_status = 502


class ArkFileProcessingFailedError(AppError):
    """Ark Files API failed to process the video (timeout or error)."""

    code = ErrorCode.ARK_FILE_PROCESSING_FAILED
    http_status = 502


class ArkRateLimitedError(AppError):
    """Ark API rate limit exceeded; retry after backoff."""

    code = ErrorCode.ARK_RATE_LIMITED
    http_status = 429


class ArkModelNotAvailableError(AppError):
    """The requested Ark model ID is unavailable or misconfigured."""

    code = ErrorCode.ARK_MODEL_NOT_AVAILABLE
    http_status = 502


class ModelOutputInvalidError(AppError):
    """Model output could not be parsed or failed validation."""

    code = ErrorCode.MODEL_OUTPUT_INVALID
    http_status = 502


class TaskCancelledError(AppError):
    """Task was cancelled by user request."""

    code = ErrorCode.TASK_CANCELLED
    http_status = 410


class TaskNotFoundError(AppError):
    """Task ID does not exist in the database."""

    code = ErrorCode.TASK_NOT_FOUND
    http_status = 404


class PromptNotFoundError(AppError):
    """Prompt template ID does not exist."""

    code = ErrorCode.PROMPT_NOT_FOUND
    http_status = 404


class PromptVersionConflictError(AppError):
    """Prompt template update conflicts with the stored version."""

    code = ErrorCode.PROMPT_VERSION_CONFLICT
    http_status = 409


class MatchNotFoundError(AppError):
    """Match ID does not exist in the database."""

    code = ErrorCode.MATCH_NOT_FOUND
    http_status = 404


class UploadFailedError(AppError):
    """Multi-file upload failed; all partial TOS objects are rolled back."""

    code = ErrorCode.UPLOAD_FAILED
    http_status = 500


class UploadTooLargeError(AppError):
    """Upload exceeds the configured per-file, total-size, or file-count limit."""

    code = ErrorCode.UPLOAD_TOO_LARGE
    http_status = 413


def is_retryable(exc: BaseException) -> bool:
    """Return True if *exc* represents a transient failure worth retrying."""
    if isinstance(exc, AppError):
        return exc.retryable
    # Network / transient SDK errors are retryable by default.
    return not isinstance(exc, (ValueError, TypeError, KeyError, AttributeError))
