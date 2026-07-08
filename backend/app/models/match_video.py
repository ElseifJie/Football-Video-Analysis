"""MatchVideo model for individual video files within a match."""
from __future__ import annotations

from typing import TYPE_CHECKING, Optional

from sqlalchemy import ForeignKey, Integer, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.models.match import Match


class MatchVideo(Base, TimestampMixin):
    """A single video file belonging to a Match."""

    __tablename__ = "match_videos"
    __table_args__ = (
        UniqueConstraint("match_id", "sequence", name="uq_match_video_sequence"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    match_id: Mapped[str] = mapped_column(
        Text, ForeignKey("matches.id", ondelete="CASCADE"), nullable=False, index=True
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    filename: Mapped[str] = mapped_column(Text, nullable=False)
    original_filename: Mapped[str] = mapped_column(Text, nullable=False)
    object_key: Mapped[str] = mapped_column(Text, nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    format: Mapped[str] = mapped_column(Text, nullable=False)
    duration_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)

    match: Mapped["Match"] = relationship("Match", back_populates="videos")

    def __repr__(self) -> str:  # pragma: no cover
        return f"<MatchVideo seq={self.sequence} {self.filename}>"
