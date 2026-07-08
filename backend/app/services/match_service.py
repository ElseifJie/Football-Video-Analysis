"""Match CRUD and analysis-trigger service."""
from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import MatchNotFoundError
from app.core.logging import get_logger
from app.models.match import Match
from app.schemas.match import MatchListFilters

logger = get_logger(__name__)


def get_match(db: Session, match_id: str) -> Match:
    """Return the match with *match_id* (primary key), raising MatchNotFoundError if absent."""
    match = db.get(Match, match_id)
    if match is None:
        raise MatchNotFoundError(f"match {match_id} not found")
    return match


def list_matches(db: Session, filters: MatchListFilters) -> tuple[list[Match], int]:
    """Paginated match listing with optional keyword filter. Returns (rows, total)."""
    stmt = select(Match)
    if filters.keyword:
        like = f"%{filters.keyword}%"
        stmt = stmt.where(Match.match_id.like(like))

    stmt = stmt.order_by(Match.created_at.desc())

    count_stmt = select(func.count()).select_from(stmt.subquery())
    total = db.scalar(count_stmt) or 0

    page = max(1, filters.page)
    page_size = max(1, min(100, filters.page_size))
    stmt = stmt.offset((page - 1) * page_size).limit(page_size)
    return list(db.scalars(stmt)), total


def delete_match(db: Session, match: Match) -> None:
    """Delete match records and TOS objects.

    TOS deletion failures are logged but do not block DB deletion (best
    effort): orphaned TOS objects are preferable to a dangling DB record
    the user cannot remove. Callers can correlate via logs to clean up.
    """
    from app.services.tos.client import TosStorageClient

    client = TosStorageClient()
    for video in match.videos:
        try:
            client.delete_object(match.bucket, video.object_key)
        except Exception as e:
            logger.warning(
                "tos delete failed during match removal",
                extra={
                    "match_id": match.match_id,
                    "object_key": video.object_key,
                    "error": str(e),
                },
            )

    db.delete(match)


def tos_uri_for_match(match: Match) -> str:
    """Build the tos:// URI for the match's TOS directory."""
    return f"tos://{match.bucket}/{match.prefix}/"
