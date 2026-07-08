"""Event relation model (design doc §10.6).

A separate relation table (vs a single FK) because one event may participate
in multiple typed relations: ASSISTS, OWN_GOAL_FOR, FOUL_CARD, TACKLE_FOUL,
SECOND_YELLOW_RED, SHOT_SAVE, FOLLOWED_BY_*, etc.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.detected_event import DetectedEvent


class EventRelation(Base):
    """A typed edge between two events (ASSISTS, FOUL_CARD, SHOT_SAVE, etc.)."""

    __tablename__ = "event_relations"
    __table_args__ = (
        UniqueConstraint(
            "source_event_id", "target_event_id", "relation_type",
            name="uq_event_relation",
        ),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    source_event_id: Mapped[str] = mapped_column(
        Text, ForeignKey("detected_events.id", ondelete="CASCADE"), nullable=False, index=True
    )
    target_event_id: Mapped[str] = mapped_column(
        Text, ForeignKey("detected_events.id", ondelete="CASCADE"), nullable=False, index=True
    )
    relation_type: Mapped[str] = mapped_column(Text, nullable=False)

    source_event: Mapped["DetectedEvent"] = relationship(
        "DetectedEvent", foreign_keys=[source_event_id], back_populates="source_relations"
    )
    target_event: Mapped["DetectedEvent"] = relationship(
        "DetectedEvent", foreign_keys=[target_event_id], back_populates="target_relations"
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<EventRelation {self.relation_type} {self.source_event_id[:6]}->{self.target_event_id[:6]}>"
