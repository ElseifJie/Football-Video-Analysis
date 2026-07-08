"""Match model for tracking uploaded video sets."""
from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import Integer, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.models.match_video import MatchVideo


class Match(Base, TimestampMixin):
    """A uploaded match = a set of video files under one TOS folder."""

    __tablename__ = "matches"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    match_id: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    bucket: Mapped[str] = mapped_column(Text, nullable=False)
    prefix: Mapped[str] = mapped_column(Text, nullable=False)
    video_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_size_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="UPLOADED")

    videos: Mapped[list["MatchVideo"]] = relationship(
        "MatchVideo", back_populates="match", cascade="all, delete-orphan",
        order_by="MatchVideo.sequence",
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Match {self.match_id} videos={self.video_count}>"
