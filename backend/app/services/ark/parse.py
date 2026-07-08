"""Model response parsing (design doc §9.4, Plan D fallback).

Two-stage strategy:
  1. Try to extract and validate a JSON block (preferred path).
  2. If JSON parsing fails, fall back to the narrative parser which extracts
     events from the structured 【key】value format the model tends to emit.

Only when both paths fail (or yield zero events) do we return ``needs_repair``
so the pipeline can issue one structure-only repair retry.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from pydantic import ValidationError

from app.schemas.event import ModelEvent, ModelEventOutput
from app.services.ark.narrative import parse_narrative
from app.services.events.catalog import EventCatalog, get_catalog
from app.services.events.rules import (
    ValidationResult,
    normalize_attributes,
    validate_event,
)

_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.MULTILINE)


def strip_code_fences(text: str) -> str:
    """Remove leading/trailing ```json fences and surrounding whitespace."""
    if not text:
        return ""
    stripped = text.strip()
    return _FENCE_RE.sub("", stripped).strip()


def _extract_json_object(text: str) -> str:
    """Best-effort isolation of the first balanced JSON object."""
    text = strip_code_fences(text)
    start = text.find("{")
    if start < 0:
        return text
    depth = 0
    in_str = False
    esc = False
    for i in range(start, len(text)):
        c = text[i]
        if in_str:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
        else:
            if c == '"':
                in_str = True
            elif c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    return text[start:i + 1]
    return text[start:]


@dataclass
class ParseResult:
    ok: bool
    output: ModelEventOutput | None = None
    errors: list[str] = field(default_factory=list)
    raw_text: str = ""

    @property
    def needs_repair(self) -> bool:
        return not self.ok


def parse_model_output(raw_text: str, video_filename: str, catalog: EventCatalog | None = None) -> ParseResult:
    """Parse + validate one model response. Does not perform dedup.

    Tries JSON first, then falls back to the narrative parser. Returns
    ``ok=True`` if either path yields at least one valid event.
    """
    catalog = catalog or get_catalog()
    if not raw_text or not raw_text.strip():
        return ParseResult(ok=False, errors=["empty model response"], raw_text=raw_text)

    json_result = _try_json_parse(raw_text, video_filename, catalog)
    if json_result is not None:
        return json_result

    # JSON path failed — try the narrative fallback.
    narrative_result = _try_narrative_parse(raw_text, video_filename, catalog)
    if narrative_result is not None:
        return narrative_result

    # Both paths failed; surface a concise error so the repair retry can run.
    return ParseResult(
        ok=False,
        errors=[
            "model output is neither valid JSON nor parseable narrative; "
            f"first 200 chars: {raw_text[:200]!r}"
        ],
        raw_text=raw_text,
    )


def _try_json_parse(
    raw_text: str, video_filename: str, catalog: EventCatalog
) -> ParseResult | None:
    """Attempt JSON extraction + schema validation. Returns None if no JSON found."""
    body = _extract_json_object(raw_text)
    if not body or "{" not in body:
        return None
    try:
        data = json.loads(body)
    except json.JSONDecodeError:
        return None

    try:
        if "video_filename" not in data and video_filename:
            data["video_filename"] = video_filename
        output = ModelEventOutput.model_validate(data)
    except ValidationError:
        # JSON was present but schema invalid — let the narrative parser try,
        # because the model may have emitted a partial JSON alongside narrative.
        return None

    semantic_errors: list[str] = []
    for ev in output.events:
        res: ValidationResult = validate_event(ev.model_dump(), None, catalog)
        semantic_errors.extend(res.errors)
        if res.valid:
            ev.attributes = normalize_attributes(ev.event_code, ev.attributes, catalog)

    if semantic_errors:
        return ParseResult(ok=False, errors=semantic_errors, raw_text=raw_text, output=output)

    if not output.video_filename:
        output.video_filename = video_filename
    return ParseResult(ok=True, output=output, raw_text=raw_text)


def _try_narrative_parse(
    raw_text: str, video_filename: str, catalog: EventCatalog
) -> ParseResult | None:
    """Attempt narrative extraction. Returns None if no 【】 markers found."""
    if "【" not in raw_text:
        return None

    raw_events = parse_narrative(
        raw_text,
        video_filename=video_filename,
        valid_codes=set(catalog.codes),
    )
    if not raw_events:
        return None

    # Validate each extracted event; keep the valid ones, drop the rest.
    kept: list[ModelEvent] = []
    errors: list[str] = []
    for ev_dict in raw_events:
        res = validate_event(ev_dict, None, catalog)
        if res.valid:
            ev_dict["attributes"] = normalize_attributes(
                ev_dict["event_code"], ev_dict.get("attributes"), catalog
            )
            kept.append(ModelEvent.model_validate(ev_dict))
        else:
            errors.extend(res.errors)

    if not kept:
        return ParseResult(
            ok=False,
            errors=["narrative parser found events but none passed validation"] + errors[:5],
            raw_text=raw_text,
        )

    output = ModelEventOutput(video_filename=video_filename, events=kept)
    return ParseResult(ok=True, output=output, raw_text=raw_text)
