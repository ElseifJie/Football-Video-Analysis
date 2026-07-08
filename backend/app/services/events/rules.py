"""Event validation, attribute normalization, deduplication and relation rules.

Implements design doc §5.3 (time bounds), §5.4 (dedup & cross-type relations),
§5.5 (confidence) and §9.3.1 (attribute minimum spec).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable

from app.core.config import settings
from app.services.events.catalog import EventCatalog, get_catalog
from app.services.events.time import validate_time_bounds

UNKNOWN = "UNKNOWN"


@dataclass
class ValidationResult:
    valid: bool
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _is_unknown(attrs: dict[str, Any], key: str) -> bool:
    return key not in attrs or attrs[key] in (None, "", UNKNOWN)


def validate_attributes(spec_code: str, attrs: dict[str, Any] | None, catalog: EventCatalog) -> list[str]:
    """Return list of missing-required-attribute names for the event code."""
    if attrs is None:
        attrs = {}
    spec = catalog.by_code.get(spec_code)
    if spec is None or not spec.required_attributes:
        return []
    missing: list[str] = []
    for key, allowed in spec.required_attributes.items():
        if _is_unknown(attrs, key):
            missing.append(key)
        elif allowed != ["string"] and attrs[key] not in allowed and attrs[key] is not True:
            # value outside the allowed enum (string-typed fields accept anything)
            missing.append(key)
    return missing


def normalize_attributes(spec_code: str, attrs: dict[str, Any] | None, catalog: EventCatalog) -> dict[str, Any]:
    """Fill missing required attributes with UNKNOWN where applicable.

    Boolean fields (e.g. SUBSTITUTION.completed) are left untouched so the
    formal-result filter can reject ``completed != true``.
    """
    if attrs is None:
        attrs = {}
    spec = catalog.by_code.get(spec_code)
    if spec is None:
        return attrs
    out = dict(attrs)
    for key, allowed in spec.required_attributes.items():
        if _is_unknown(out, key):
            if allowed == ["true"]:
                continue  # leave for formal filter to reject
            out[key] = UNKNOWN
    return out


def validate_event(event: dict[str, Any], video_duration_ms: int | None, catalog: EventCatalog) -> ValidationResult:
    """Full structural validation of a single model-output event dict."""
    res = ValidationResult(valid=True)

    code = event.get("event_code")
    if code is None or code not in catalog.by_code:
        res.valid = False
        res.errors.append(f"unknown event_code: {code!r}")
    else:
        missing = validate_attributes(code, event.get("attributes"), catalog)
        if missing:
            res.warnings.append(f"missing required attributes: {missing}")

    for f in ("start_time_ms", "key_moment_ms", "end_time_ms"):
        v = event.get(f)
        if not isinstance(v, int) or isinstance(v, bool):
            res.valid = False
            res.errors.append(f"{f} must be an integer, got {v!r}")

    if res.valid:
        start = int(event["start_time_ms"])
        key = int(event["key_moment_ms"])
        end = int(event["end_time_ms"])
        if not validate_time_bounds(start, key, end, video_duration_ms):
            res.valid = False
            res.errors.append(
                f"invalid time bounds: start={start} key={key} end={end} dur={video_duration_ms}"
            )

    conf = event.get("confidence")
    if not isinstance(conf, (int, float)) or not (0 <= float(conf) <= 1):
        res.valid = False
        res.errors.append(f"confidence must be in [0,1], got {conf!r}")

    desc = event.get("description") or ""
    if not isinstance(desc, str) or not desc.strip():
        res.valid = False
        res.errors.append("description must be non-empty and describe visual evidence")

    return res


# --------------------------------------------------------------------------- #
# Formal-result filtering (§5.4 rules 7-9, §9.3.1)
# --------------------------------------------------------------------------- #
def is_formal_event(event: dict[str, Any], code: str) -> bool:
    """Decide whether a validated event enters the formal result/summary."""
    # Replays never count.
    if event.get("replay") is True:
        return False
    attrs = event.get("attributes") or {}
    if code == "GOAL" and attrs.get("var_status") == "OVERTURNED":
        return False
    if code == "SUBSTITUTION" and attrs.get("completed") is not True:
        return False
    return True


# --------------------------------------------------------------------------- #
# Deduplication (§5.4 rules 1-3)
# --------------------------------------------------------------------------- #
def interval_iou(a_start: int, a_end: int, b_start: int, b_end: int) -> float:
    """Intersection-over-union of two [start, end] intervals in ms."""
    inter = max(0, min(a_end, b_end) - max(a_start, b_start))
    if inter == 0:
        return 0.0
    union = max(a_end, b_end) - min(a_start, b_start)
    if union <= 0:
        return 0.0
    return inter / union


def _is_instantaneous(ev: dict[str, Any]) -> bool:
    return int(ev.get("start_time_ms", 0)) == int(ev.get("end_time_ms", 0))


@dataclass
class DedupResult:
    kept: list[dict[str, Any]]
    dropped: list[tuple[dict[str, Any], str]]


def deduplicate_events(
    events: Iterable[dict[str, Any]],
    iou_threshold: float | None = None,
    point_window_ms: int | None = None,
) -> DedupResult:
    """Same-video, same-code deduplication.

    - Interval events with IoU >= threshold are merged.
    - Instantaneous events within ``point_window_ms`` are merged.
    The higher-confidence record wins; descriptions prefer the more complete one.
    """
    iou_threshold = settings.event_dedup_iou_threshold if iou_threshold is None else iou_threshold
    point_window = settings.event_dedup_point_window_ms if point_window_ms is None else point_window_ms

    # Group by event_code preserving catalog order.
    by_code: dict[str, list[dict[str, Any]]] = {}
    for ev in events:
        by_code.setdefault(ev["event_code"], []).append(ev)

    kept: list[dict[str, Any]] = []
    dropped: list[tuple[dict[str, Any], str]] = []

    for group in by_code.values():
        # Sort by start time then confidence desc for stable merging.
        ordered = sorted(group, key=lambda e: (int(e["start_time_ms"]), -float(e["confidence"])))
        survivors: list[dict[str, Any]] = []
        for ev in ordered:
            merged_into = None
            for s in survivors:
                if _is_instantaneous(ev) and _is_instantaneous(s):
                    same = (
                        abs(int(ev["key_moment_ms"]) - int(s["key_moment_ms"])) <= point_window
                    )
                else:
                    same = interval_iou(
                        int(ev["start_time_ms"]), int(ev["end_time_ms"]),
                        int(s["start_time_ms"]), int(s["end_time_ms"]),
                    ) >= iou_threshold
                if same:
                    merged_into = s
                    break
            if merged_into is None:
                survivors.append(ev)
            else:
                _merge_into(merged_into, ev)
                dropped.append((ev, f"duplicate of kept event at {merged_into['key_moment_ms']}ms"))
        kept.extend(survivors)

    # Restore catalog order so downstream summaries are deterministic.
    catalog = get_catalog()
    order = {code: i for i, code in enumerate(catalog.codes)}
    kept.sort(key=lambda e: (order.get(e["event_code"], 999), int(e["start_time_ms"])))
    return DedupResult(kept=kept, dropped=dropped)


def _merge_into(winner: dict[str, Any], loser: dict[str, Any]) -> None:
    """Merge ``loser`` into ``winner`` per §5.4 rule 3."""
    if float(loser["confidence"]) > float(winner["confidence"]):
        # Swap core fields but keep winner identity.
        for k in ("confidence", "description", "attributes"):
            winner[k], loser[k] = loser[k], winner[k]
    # Prefer the longer description if it carries more info.
    if len(str(loser.get("description", ""))) > len(str(winner.get("description", ""))):
        winner["description"] = loser["description"]
    meta = winner.setdefault("dedup_metadata", {"merged_with": []})
    if isinstance(meta, dict):
        meta.setdefault("merged_with", []).append(
            {
                "event_ref": loser.get("event_ref"),
                "key_moment_ms": loser.get("key_moment_ms"),
                "confidence": loser.get("confidence"),
            }
        )


# --------------------------------------------------------------------------- #
# Cross-type relation validation (§5.4 rules 5-9)
# --------------------------------------------------------------------------- #
VALID_RELATIONS = {
    "ASSISTS",            # PASS/ASSIST -> GOAL
    "OWN_GOAL_FOR",       # OWN_GOAL -> GOAL
    "FOUL_CARD",          # FOUL -> YELLOW_CARD / RED_CARD
    "TACKLE_FOUL",        # TACKLE -> FOUL
    "SECOND_YELLOW_RED",  # YELLOW_CARD -> RED_CARD
    "SHOT_SAVE",          # SHOT -> SAVE
    "FOLLOWED_BY_SAVE",
}

# Relation type -> (allowed source code, required target code)
_RELATION_CONSTRAINTS = {
    "ASSISTS": ("ASSIST", "GOAL"),
    "OWN_GOAL_FOR": ("OWN_GOAL", "GOAL"),
    "FOUL_CARD": ("FOUL", None),       # target = card
    "TACKLE_FOUL": ("TACKLE", "FOUL"),
    "SECOND_YELLOW_RED": ("YELLOW_CARD", "RED_CARD"),
    "SHOT_SAVE": ("SHOT", "SAVE"),
    "FOLLOWED_BY_SAVE": ("SHOT", "SAVE"),
}


def validate_relation(
    relation_type: str,
    source_code: str,
    target_code: str,
) -> bool:
    """Check a typed relation against §5.4 rules 5-9."""
    if relation_type not in _RELATION_CONSTRAINTS:
        return False
    src_required, tgt_required = _RELATION_CONSTRAINTS[relation_type]
    if source_code != src_required:
        return False
    if tgt_required is not None and target_code != tgt_required:
        return False
    if tgt_required is None:
        # FOUL_CARD: target must be a card.
        return target_code in ("YELLOW_CARD", "RED_CARD")
    return True


def find_orphans(events: list[dict[str, Any]]) -> list[str]:
    """Return relation violations that should be flagged (e.g. ASSIST w/o GOAL)."""
    codes_by_ref = {ev.get("event_ref"): ev["event_code"] for ev in events if ev.get("event_ref")}
    issues: list[str] = []
    for ev in events:
        code = ev["event_code"]
        if code == "ASSIST":
            target = _find_relation_target(ev, "ASSISTS")
            if target is None or codes_by_ref.get(target) != "GOAL":
                issues.append(f"ASSIST {ev.get('event_ref')} has no associated GOAL")
    return issues


def _find_relation_target(ev: dict[str, Any], rel_type: str) -> str | None:
    for rel in ev.get("relations", []) or []:
        if rel.get("relation_type") == rel_type:
            return rel.get("target_event_ref")
    return None
