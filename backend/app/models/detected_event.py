"""Detected event model (design doc §10.5)."""
from __future__ import annotations

from typing import TYPE_CHECKING, Any, Optional

from sqlalchemy import Float, ForeignKey, Index, Integer, JSON, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.models.task_video import TaskVideo


class DetectedEvent(Base, TimestampMixin):
    """A single detected event (goal, foul, shot, etc.) within a video."""

    __tablename__ = "detected_events"
    __table_args__ = (
        Index("ix_events_task_code", "task_id", "event_code"),
        Index("ix_events_video_start", "video_id", "start_time_ms"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    task_id: Mapped[str] = mapped_column(
        Text, ForeignKey("analysis_tasks.id", ondelete="CASCADE"), nullable=False
    )
    video_id: Mapped[str] = mapped_column(
        Text, ForeignKey("task_videos.id", ondelete="CASCADE"), nullable=False
    )
    event_ref: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    event_code: Mapped[str] = mapped_column(Text, nullable=False)
    priority: Mapped[str] = mapped_column(Text, nullable=False)  # P0 / P1

    start_time_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    key_moment_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    end_time_ms: Mapped[int] = mapped_column(Integer, nullable=False)

    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    attributes: Mapped[Optional[Any]] = mapped_column(JSON, nullable=True)
    dedup_metadata: Mapped[Optional[Any]] = mapped_column(JSON, nullable=True)

    video: Mapped["TaskVideo"] = relationship("TaskVideo", back_populates="events")
    source_relations: Mapped[list["EventRelation"]] = relationship(
        "EventRelation",
        foreign_keys="EventRelation.source_event_id",
        back_populates="source_event",
        cascade="all, delete-orphan",
    )
    target_relations: Mapped[list["EventRelation"]] = relationship(
        "EventRelation",
        foreign_keys="EventRelation.target_event_id",
        back_populates="target_event",
        cascade="all, delete-orphan",
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<DetectedEvent {self.event_code} @{self.key_moment_ms}ms>"
