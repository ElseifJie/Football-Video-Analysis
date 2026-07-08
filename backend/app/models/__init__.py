"""ORM models. Importing this package registers all mappers."""
from app.models.analysis_attempt import AnalysisAttempt
from app.models.analysis_task import AnalysisTask
from app.models.detected_event import DetectedEvent
from app.models.enums import (
    AttemptStage,
    AttemptStatus,
    FileStatus,
    Priority,
    TaskStatus,
)
from app.models.event_relation import EventRelation
from app.models.match import Match
from app.models.match_video import MatchVideo
from app.models.prompt_template import PromptTemplate
from app.models.task_video import TaskVideo

__all__ = [
    "AnalysisAttempt",
    "AnalysisTask",
    "AttemptStage",
    "AttemptStatus",
    "DetectedEvent",
    "EventRelation",
    "FileStatus",
    "Match",
    "MatchVideo",
    "Priority",
    "PromptTemplate",
    "TaskStatus",
    "TaskVideo",
]
