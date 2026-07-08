"""Summary aggregation & JSON export (design doc §7.4, §13).

The summary is computed on the fly from ``detected_events`` against the fixed
event catalog so that detail and summary can never drift apart. Zero-count
rows are always present (§7.4 rule 2 / §13).
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.analysis_task import AnalysisTask
from app.models.detected_event import DetectedEvent
from app.models.event_relation import EventRelation
from app.models.task_video import TaskVideo
from app.schemas.task import OccurrenceOut, SummaryRow
from app.services.events.catalog import EventCatalog, get_catalog
from app.services.events.time import format_ms


def _load_events_for_task(db: Session, task_id: str) -> list[DetectedEvent]:
    stmt = (
        select(DetectedEvent)
        .where(DetectedEvent.task_id == task_id)
        .order_by(DetectedEvent.event_code, DetectedEvent.start_time_ms)
    )
    return list(db.scalars(stmt))


def _load_relations_for_task(db: Session, event_ids: list[str]) -> dict[str, list[dict[str, Any]]]:
    if not event_ids:
        return {}
    stmt = select(EventRelation).where(EventRelation.source_event_id.in_(event_ids))
    out: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for rel in db.scalars(stmt):
        out[rel.source_event_id].append(
            {"relation_type": rel.relation_type, "target_event_id": rel.target_event_id}
        )
    return out


def _video_lookup(db: Session, task_id: str) -> dict[str, TaskVideo]:
    stmt = select(TaskVideo).where(TaskVideo.task_id == task_id)
    return {v.id: v for v in db.scalars(stmt)}


def build_summary(db: Session, task: AnalysisTask, catalog: EventCatalog | None = None) -> list[SummaryRow]:
    """Build the per-event-code summary rows for *task*, including all occurrences."""
    catalog = catalog or get_catalog()
    events = _load_events_for_task(db, task.id)
    relations = _load_relations_for_task(db, [e.id for e in events])
    videos = _video_lookup(db, task.id)

    grouped: dict[str, list[DetectedEvent]] = defaultdict(list)
    for ev in events:
        grouped[ev.event_code].append(ev)

    rows: list[SummaryRow] = []
    for spec in catalog.ordered_summary_rows():
        occurrences = [
            OccurrenceOut(
                video_sequence=videos[ev.video_id].sequence,
                video_filename=videos[ev.video_id].filename,
                event_id=ev.id,
                event_ref=ev.event_ref,
                start_time_ms=ev.start_time_ms,
                key_moment_ms=ev.key_moment_ms,
                end_time_ms=ev.end_time_ms,
                start_time=format_ms(ev.start_time_ms),
                key_moment=format_ms(ev.key_moment_ms),
                end_time=format_ms(ev.end_time_ms),
                confidence=ev.confidence,
                description=ev.description,
                attributes=ev.attributes,
                relations=relations.get(ev.id, []),
            )
            for ev in grouped.get(spec.code, [])
        ]
        rows.append(
            SummaryRow(
                priority=spec.priority,
                event_code=spec.code,
                name_zh=spec.name_zh,
                count=len(occurrences),
                occurrences=occurrences,
            )
        )
    return rows


def build_export(db: Session, task: AnalysisTask, catalog: EventCatalog | None = None) -> dict[str, Any]:
    """Build the full JSON export payload for *task* (summary + videos + raw metadata)."""
    catalog = catalog or get_catalog()
    summary = build_summary(db, task, catalog)
    videos = list(
        db.scalars(select(TaskVideo).where(TaskVideo.task_id == task.id).order_by(TaskVideo.sequence))
    )
    video_docs = [
        {
            "sequence": v.sequence,
            "filename": v.filename,
            "source_uri": v.source_uri,
            "duration_ms": v.duration_ms,
            "status": v.status,
            "error_code": v.error_code,
            "error_message": v.error_message,
        }
        for v in videos
    ]
    errors = []
    if task.failed_files:
        failed = [
            {"video_filename": v.filename, "sequence": v.sequence,
             "error_code": v.error_code, "error_message": v.error_message}
            for v in videos if v.status == "FAILED"
        ]
        errors.extend(failed)

    task_doc = {
        "id": task.id,
        "match_id": task.match_id,
        "tos_uri": task.tos_uri,
        "status": task.status,
        "model_id": task.model_id,
        "event_rule_version": task.event_rule_version,
        "preprocessing": {
            "mode": task.preprocess_mode,
            **(task.preprocess_config or {}),
        },
        "prompt": {
            "name": task.prompt_name_snapshot,
            "version": task.prompt_version_snapshot,
        },
        "created_at": _iso(task.created_at),
        "started_at": _iso(task.started_at),
        "finished_at": _iso(task.finished_at),
    }
    return {
        "schema_version": "1.0",
        "task": task_doc,
        "videos": video_docs,
        "summary": [r.model_dump() for r in summary],
        "errors": errors,
    }


def _iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.isoformat()
