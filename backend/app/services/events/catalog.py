"""Versioned football event catalog loader (design doc §5.6).

The catalog is the single source of truth for event codes, priorities,
definitions and exclusion boundaries. It is embedded in the model prompt and
used to validate model output and to backfill zero-count summary rows.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

CATALOG_PATH = Path(__file__).resolve().parents[2] / "data" / "event_rules.json"
EVENT_RULE_VERSION = "football-events-1.0"


@dataclass(frozen=True)
class EventSpec:
    code: str
    name_zh: str
    priority: str  # "P0" / "P1"
    definition: str
    exclusions: str
    required_attributes: dict[str, list[str]] = field(default_factory=dict)


@dataclass(frozen=True)
class EventCatalog:
    version: str
    events: tuple[EventSpec, ...]
    relation_types: tuple[str, ...]

    @property
    def by_code(self) -> dict[str, EventSpec]:
        return {e.code: e for e in self.events}

    @property
    def codes(self) -> tuple[str, ...]:
        return tuple(e.code for e in self.events)

    @property
    def p0_codes(self) -> tuple[str, ...]:
        return tuple(e.code for e in self.events if e.priority == "P0")

    @property
    def p1_codes(self) -> tuple[str, ...]:
        return tuple(e.code for e in self.events if e.priority == "P1")

    def ordered_summary_rows(self) -> list[EventSpec]:
        """P0 first (catalog order), then P1 — fixed for every summary."""
        return list(self.events)


def _load_catalog(path: Path = CATALOG_PATH) -> EventCatalog:
    raw = json.loads(path.read_text(encoding="utf-8"))
    events = tuple(
        EventSpec(
            code=e["code"],
            name_zh=e["name_zh"],
            priority=e["priority"],
            definition=e["definition"],
            exclusions=e["exclusions"],
            required_attributes=e.get("required_attributes", {}),
        )
        for e in raw["events"]
    )
    return EventCatalog(
        version=raw.get("version", EVENT_RULE_VERSION),
        events=events,
        relation_types=tuple(raw.get("relation_types", [])),
    )


@lru_cache
def get_catalog() -> EventCatalog:
    return _load_catalog()


def catalog_for_prompt(catalog: EventCatalog) -> str:
    """Render the catalog as a text block embedded into the system prompt."""
    lines = [f"# 事件目录（版本 {catalog.version}）"]
    for spec in catalog.events:
        lines.append(
            f"\n## [{spec.priority}] {spec.code} — {spec.name_zh}\n"
            f"- 判定：{spec.definition}\n"
            f"- 排除：{spec.exclusions}"
        )
        if spec.required_attributes:
            attrs = "; ".join(
                f"{k}∈{{{', '.join(v)}}}" for k, v in spec.required_attributes.items()
            )
            lines.append(f"- 必填属性：{attrs}")
    return "\n".join(lines)


def attribute_schema_for_prompt(catalog: EventCatalog) -> str:
    """Compact attribute-minimum-spec table for the output contract."""
    rows = ["| 事件 | 必填属性 |", "|---|---|"]
    for spec in catalog.events:
        if spec.required_attributes:
            attrs = ", ".join(
                f"{k}∈{{{', '.join(v)}}}" for k, v in spec.required_attributes.items()
            )
        else:
            attrs = "—"
        rows.append(f"| {spec.code} | {attrs} |")
    return "\n".join(rows)


def validate_event_code(code: str) -> bool:
    return code in get_catalog().by_code
