"""Lifecycle status enums for tasks and files.

State machine reference (see design doc §8):

Task:
    PENDING -> PROCESSING -> AGGREGATING -> SUCCEEDED
                                  \\-> PARTIAL_FAILED
                                  \\-> FAILED
    任意非终态 -> CANCELLING -> CANCELLED

    DISCOVERING / QUEUED are legacy intermediate states kept only for
    backwards-compatible recovery of old DB rows; new tasks transition
    directly from PENDING to PROCESSING.

File:
    PENDING -> TRANSCODING -> REGISTERING -> PREPROCESSING -> ANALYZING
            -> VALIDATING -> SUCCEEDED
    任意执行态 -> RETRY_WAIT -> 对应执行态
    任意非终态 -> FAILED / CANCELLED
"""
from __future__ import annotations

from enum import Enum


class TaskStatus(str, Enum):
    """Lifecycle states for an analysis task (see module docstring for transitions)."""

    PENDING = "PENDING"
    DISCOVERING = "DISCOVERING"
    QUEUED = "QUEUED"
    PROCESSING = "PROCESSING"
    AGGREGATING = "AGGREGATING"
    SUCCEEDED = "SUCCEEDED"
    PARTIAL_FAILED = "PARTIAL_FAILED"
    FAILED = "FAILED"
    CANCELLING = "CANCELLING"
    CANCELLED = "CANCELLED"


TASK_TERMINAL_STATES = {
    TaskStatus.SUCCEEDED,
    TaskStatus.PARTIAL_FAILED,
    TaskStatus.FAILED,
    TaskStatus.CANCELLED,
}


class FileStatus(str, Enum):
    """Processing states for a single video file within a task."""

    PENDING = "PENDING"
    TRANSCODING = "TRANSCODING"
    REGISTERING = "REGISTERING"
    PREPROCESSING = "PREPROCESSING"
    ANALYZING = "ANALYZING"
    VALIDATING = "VALIDATING"
    RETRY_WAIT = "RETRY_WAIT"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


FILE_TERMINAL_STATES = {FileStatus.SUCCEEDED, FileStatus.FAILED, FileStatus.CANCELLED}

# Processing stages that contribute to weighted progress.
FILE_STAGE_WEIGHTS = {
    FileStatus.TRANSCODING: 0.20,    # includes registration for mp4
    FileStatus.REGISTERING: 0.20,
    FileStatus.PREPROCESSING: 0.25,
    FileStatus.ANALYZING: 0.40,
    FileStatus.VALIDATING: 0.10,
}

# Overall pipeline stage weighting applied at task level.
TASK_STAGE_WEIGHTS = {
    "discovery": 0.05,
    "transcode_register": 0.20,
    "preprocess": 0.25,
    "analyze": 0.40,
    "validate_aggregate": 0.10,
}


class AttemptStage(str, Enum):
    """Stages recorded per analysis attempt for observability."""

    REGISTER = "REGISTER"
    PREPROCESS = "PREPROCESS"
    INFER = "INFER"
    REPAIR = "REPAIR"


class AttemptStatus(str, Enum):
    """Outcome of a single analysis attempt."""

    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"


class Priority(str, Enum):
    """Event priority tier (P0 = key events, P1 = secondary)."""

    P0 = "P0"
    P1 = "P1"
