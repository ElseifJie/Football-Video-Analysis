"""Analysis attempt model (design doc §10.4)."""
from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any, Optional

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.models.task_video import TaskVideo


class AnalysisAttempt(Base):
    """One inference attempt for a video file (includes retries and repairs)."""

    __tablename__ = "analysis_attempts"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    video_id: Mapped[str] = mapped_column(
        Text, ForeignKey("task_videos.id", ondelete="CASCADE"), nullable=False, index=True
    )
    attempt_no: Mapped[int] = mapped_column(Integer, nullable=False)
    stage: Mapped[str] = mapped_column(Text, nullable=False)  # REGISTER/PREPROCESS/INFER/REPAIR
    status: Mapped[str] = mapped_column(Text, nullable=False, default="RUNNING")

    ark_request_id: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    raw_response: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    usage_json: Mapped[Optional[Any]] = mapped_column(JSON, nullable=True)

    error_code: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    video: Mapped["TaskVideo"] = relationship("TaskVideo", back_populates="attempts")

    def __repr__(self) -> str:  # pragma: no cover
        return f"<AnalysisAttempt #{self.attempt_no} {self.stage} {self.status}>"
