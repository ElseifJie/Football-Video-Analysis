"""Task video model (design doc §10.3)."""
from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Optional

from sqlalchemy import DateTime, ForeignKey, Integer, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.models.analysis_attempt import AnalysisAttempt
    from app.models.analysis_task import AnalysisTask
    from app.models.detected_event import DetectedEvent


class TaskVideo(Base, TimestampMixin):
    """A single video file within a task, tracked through the processing pipeline."""

    __tablename__ = "task_videos"
    __table_args__ = (
        UniqueConstraint("task_id", "sequence", name="uq_task_video_sequence"),
        UniqueConstraint("task_id", "object_key", name="uq_task_video_object_key"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    task_id: Mapped[str] = mapped_column(
        Text, ForeignKey("analysis_tasks.id", ondelete="CASCADE"), nullable=False, index=True
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    object_key: Mapped[str] = mapped_column(Text, nullable=False)
    source_uri: Mapped[str] = mapped_column(Text, nullable=False)
    filename: Mapped[str] = mapped_column(Text, nullable=False)
    format: Mapped[str] = mapped_column(Text, nullable=False)  # mp4 / avi
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    duration_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)

    derived_uri: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    ark_file_id: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    status: Mapped[str] = mapped_column(Text, nullable=False, default="PENDING", index=True)
    progress: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    error_code: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    task: Mapped["AnalysisTask"] = relationship("AnalysisTask", back_populates="videos")
    attempts: Mapped[list["AnalysisAttempt"]] = relationship(
        "AnalysisAttempt", back_populates="video", cascade="all, delete-orphan",
        order_by="AnalysisAttempt.attempt_no",
    )
    events: Mapped[list["DetectedEvent"]] = relationship(
        "DetectedEvent", back_populates="video", cascade="all, delete-orphan",
        order_by="DetectedEvent.start_time_ms",
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<TaskVideo seq={self.sequence} {self.filename} {self.status}>"
