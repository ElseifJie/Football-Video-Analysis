"""Analysis task model (design doc §10.2)."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin


class AnalysisTask(Base, TimestampMixin):
    """A video analysis job spanning one or more video files (design doc §10.2)."""

    __tablename__ = "analysis_tasks"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    tos_uri: Mapped[str] = mapped_column(Text, nullable=False)
    match_id: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="PENDING", index=True)
    progress: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    total_files: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    completed_files: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failed_files: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    prompt_template_id: Mapped[Optional[str]] = mapped_column(
        Text, ForeignKey("prompt_templates.id", ondelete="SET NULL"), nullable=True
    )
    prompt_name_snapshot: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    prompt_content_snapshot: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    prompt_version_snapshot: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)

    model_id: Mapped[str] = mapped_column(Text, nullable=False)
    event_rule_version: Mapped[str] = mapped_column(Text, nullable=False, default="football-events-1.0")
    preprocess_mode: Mapped[str] = mapped_column(Text, nullable=False, default="token_budget")
    preprocess_config: Mapped[Optional[Any]] = mapped_column(JSON, nullable=True)

    cancel_requested: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    idempotency_key: Mapped[Optional[str]] = mapped_column(Text, nullable=True, index=True)

    error_code: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    videos: Mapped[list["TaskVideo"]] = relationship(
        "TaskVideo", back_populates="task", cascade="all, delete-orphan",
        order_by="TaskVideo.sequence",
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<AnalysisTask {self.id[:8]} {self.status}>"
