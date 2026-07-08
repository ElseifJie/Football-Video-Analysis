"""Fallback parser for model's narrative output.

When the model does not return a JSON block (Plan D fallback), this module
extracts events from the structured narrative format the model naturally
produces:

    【事件时间区间】开始：视频播放00分02秒；结束：视频播放00分03秒
    【事件代码】CROSS
    【事件名称】传中
    【事件详情】白队未识别号码右边锋...
    ---
    【事件时间区间】...

Output is a list of plain dicts compatible with the JSON-derived shape so
``ModelEventOutput`` can validate them unchanged.
"""
from __future__ import annotations

import re
from typing import Any

# Split between events: a line of 2+ dashes.
_EVENT_SEP_RE = re.compile(r"\n\s*-{2,}\s*\n")

# Locate 【key】 markers and capture the key.
_FIELD_MARKER_RE = re.compile(r"【([^】]+)】[：:]?\s*")

# Field name aliases → normalized key.
_FIELD_ALIASES: dict[str, str] = {
    "事件代码": "event_code",
    "事件编码": "event_code",
    "事件名称": "event_name",
    "事件名": "event_name",
    "事件详情": "description",
    "事件描述": "description",
    "详情": "description",
    "描述": "description",
    "事件时间区间": "time_range",
    "时间区间": "time_range",
    "时间": "time_range",
    "开始时间": "start_time",
    "结束时间": "end_time",
    "关键时间": "key_time",
    "关键时刻": "key_time",
    "置信度": "confidence",
    "可信度": "confidence",
    "信心": "confidence",
    "回放": "replay",
    "属性": "attributes",
    "关联": "relations",
}

# Time patterns, tried in order.
_TIME_MIN_SEC_RE = re.compile(r"(\d+)\s*分\s*(\d+)\s*秒")
_TIME_COLON_RE = re.compile(r"(\d+):(\d+)(?::(\d+))?")
_TIME_SEC_RE = re.compile(r"(\d+)\s*秒")


def _parse_time_to_ms(text: str) -> int | None:
    """Parse '00分02秒' / '00:02' / '2秒' / '120' to milliseconds."""
    if not text:
        return None
    text = text.strip()

    m = _TIME_MIN_SEC_RE.search(text)
    if m:
        return (int(m.group(1)) * 60 + int(m.group(2))) * 1000

    m = _TIME_COLON_RE.search(text)
    if m:
        if m.group(3):  # HH:MM:SS
            total = (
                int(m.group(1)) * 3600
                + int(m.group(2)) * 60
                + int(m.group(3))
            )
        else:  # MM:SS
            total = int(m.group(1)) * 60 + int(m.group(2))
        return total * 1000

    m = _TIME_SEC_RE.search(text)
    if m:
        return int(m.group(1)) * 1000

    stripped = text.strip()
    if stripped.isdigit():
        return int(stripped) * 1000
    return None


def _parse_time_range(text: str) -> tuple[int, int]:
    """Parse '开始：视频播放00分02秒；结束：视频播放00分03秒' to (start_ms, end_ms)."""
    text = text.strip()
    # Split on Chinese/ASCII semicolons or em-dash.
    parts = re.split(r"[；;]|——|--", text)

    start_ms = 0
    end_ms = 0
    saw_start = False

    for part in parts:
        part = part.strip()
        if not part:
            continue
        is_start = bool(re.search(r"开始|起始|start", part, re.IGNORECASE))
        is_end = bool(re.search(r"结束|end|终止", part, re.IGNORECASE))
        # Strip label prefixes like "开始：" / "视频播放".
        cleaned = re.sub(r"^(开始|起始|结束|终止|start|end)[：:]?\s*", "", part, flags=re.IGNORECASE)
        cleaned = re.sub(r"^视频播放\s*", "", cleaned)
        cleaned = cleaned.strip()
        ms = _parse_time_to_ms(cleaned)
        if ms is None:
            continue
        if is_start:
            start_ms = ms
            saw_start = True
        elif is_end:
            end_ms = ms
        else:
            # Unlabeled segment: first → start, second → end.
            if not saw_start and start_ms == 0:
                start_ms = ms
                saw_start = True
            else:
                end_ms = ms

    if end_ms == 0 and start_ms > 0:
        end_ms = start_ms
    return start_ms, end_ms


def _extract_fields(chunk: str) -> dict[str, str]:
    """Extract 【key】value pairs from a single event chunk."""
    fields: dict[str, str] = {}
    markers = list(_FIELD_MARKER_RE.finditer(chunk))
    for i, m in enumerate(markers):
        raw_key = m.group(1).strip()
        key = _FIELD_ALIASES.get(raw_key, raw_key.lower())
        start = m.end()
        end = markers[i + 1].start() if i + 1 < len(markers) else len(chunk)
        value = chunk[start:end].strip()
        fields[key] = value
    return fields


def _parse_confidence(text: str, default: float = 0.7) -> float:
    if not text:
        return default
    m = re.search(r"\d+(?:\.\d+)?", text)
    if not m:
        return default
    try:
        v = float(m.group(0))
    except ValueError:
        return default
    # Accept 0-1 and 0-100.
    if v > 1:
        v = v / 100.0
    if not (0.0 <= v <= 1.0):
        return default
    return v


def _parse_bool(text: str) -> bool:
    if not text:
        return False
    return text.strip().lower() in ("true", "yes", "1", "是", "回放")


def parse_narrative(
    text: str,
    video_filename: str = "",
    valid_codes: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Parse narrative output into a list of event dicts.

    Each dict has the same shape as JSON-derived events so downstream
    ``ModelEventOutput`` validation works unchanged. Events with unknown
    codes (when ``valid_codes`` is provided) are dropped.
    """
    if not text or not text.strip():
        return []

    chunks = _EVENT_SEP_RE.split(text)
    events: list[dict[str, Any]] = []

    for chunk in chunks:
        chunk = chunk.strip()
        if not chunk or "【" not in chunk:
            continue
        # Drop any trailing code-fence block the model may have appended.
        fence_pos = chunk.find("```")
        if fence_pos >= 0:
            chunk = chunk[:fence_pos].rstrip()
            if not chunk:
                continue

        fields = _extract_fields(chunk)
        code = fields.get("event_code", "").strip()
        if not code:
            continue
        # Tolerate Chinese full-width whitespace/case.
        code = code.upper().replace(" ", "_")
        if valid_codes and code not in valid_codes:
            continue

        # Time range.
        start_ms = 0
        end_ms = 0
        if "time_range" in fields:
            start_ms, end_ms = _parse_time_range(fields["time_range"])
        elif "start_time" in fields or "end_time" in fields:
            start_ms = _parse_time_to_ms(fields.get("start_time", "")) or 0
            end_ms = _parse_time_to_ms(fields.get("end_time", "")) or start_ms

        if start_ms == 0 and end_ms == 0:
            # No usable time — skip; cannot place event on timeline.
            continue
        if end_ms == 0:
            end_ms = start_ms

        # Key moment: explicit > midpoint > start.
        key_ms = start_ms
        if "key_time" in fields:
            parsed_key = _parse_time_to_ms(fields["key_time"])
            if parsed_key is not None:
                key_ms = parsed_key
        elif start_ms != end_ms:
            key_ms = (start_ms + end_ms) // 2

        confidence = _parse_confidence(fields.get("confidence", ""))

        description = fields.get("description", "").strip()
        if not description:
            description = fields.get("event_name", "").strip() or code

        events.append(
            {
                "event_code": code,
                "start_time_ms": int(start_ms),
                "key_moment_ms": int(key_ms),
                "end_time_ms": int(end_ms),
                "confidence": confidence,
                "description": description,
                "replay": _parse_bool(fields.get("replay", "")),
                "attributes": {},
                "relations": [],
                "video_filename": video_filename,
            }
        )

    return events
