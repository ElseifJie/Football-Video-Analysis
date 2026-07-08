"""Time formatting utilities (design doc §5.3).

Storage and JSON use integer milliseconds; pages render ``HH:MM:SS.mmm``.
"""
from __future__ import annotations

HOUR_MS = 3_600_000
MIN_MS = 60_000
SEC_MS = 1_000


def format_ms(ms: int | float | None) -> str:
    """Render a millisecond offset as ``HH:MM:SS.mmm``. Empty for None."""
    if ms is None:
        return ""
    total = int(max(0, round(float(ms))))
    hours, rem = divmod(total, HOUR_MS)
    minutes, rem = divmod(rem, MIN_MS)
    seconds, millis = divmod(rem, SEC_MS)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}.{millis:03d}"


def parse_hhmmssmmm(text: str) -> int:
    """Parse ``HH:MM:SS.mmm`` (or ``MM:SS.mmm``) back to milliseconds."""
    text = text.strip()
    parts = text.split(":")
    if len(parts) == 2:
        hours = 0
        minutes, rest = parts
    elif len(parts) == 3:
        hours, minutes, rest = parts
    else:
        raise ValueError(f"unrecognized time format: {text!r}")
    if "." in rest:
        seconds, frac = rest.split(".", 1)
        millis = int((frac + "000")[:3])
    else:
        seconds, millis = rest, 0
    return (
        int(hours) * HOUR_MS
        + int(minutes) * MIN_MS
        + int(seconds) * SEC_MS
        + millis
    )


def validate_time_bounds(
    start_ms: int,
    key_moment_ms: int,
    end_ms: int,
    video_duration_ms: int | None = None,
) -> bool:
    """Return True iff the triple satisfies the documented ordering."""
    if start_ms < 0 or key_moment_ms < 0 or end_ms < 0:
        return False
    if not (start_ms <= key_moment_ms <= end_ms):
        return False
    if video_duration_ms is not None and video_duration_ms > 0:
        if end_ms > video_duration_ms:
            return False
    return True
