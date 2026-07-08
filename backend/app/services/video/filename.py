"""Video filename parsing & sequence validation (design doc §4.1).

Default pattern: ``<match_id>_part_<sequence>.<extension>`` (case-insensitive).
The pattern is configurable via ``VIDEO_FILENAME_PATTERN``.
"""
from __future__ import annotations

from dataclasses import dataclass

from app.core.config import settings
from app.core.errors import DuplicateSequenceError, InvalidVideoFilenameError, VideoSequenceGapError

VIDEO_EXTENSIONS = ("mp4", "avi")


@dataclass(frozen=True)
class ParsedFilename:
    filename: str
    match_id: str
    sequence: int
    extension: str  # lower-case

    @property
    def format(self) -> str:
        return self.extension


def parse_filename(filename: str) -> ParsedFilename | None:
    """Return ParsedFilename or None if the name does not match the pattern."""
    match = settings.filename_regex.match(filename)
    if not match:
        return None
    return ParsedFilename(
        filename=filename,
        match_id=match.group("match_id"),
        sequence=int(match.group("sequence")),
        extension=match.group("extension").lower(),
    )


def is_video_filename(filename: str) -> bool:
    """Cheap extension check used before regex matching."""
    name = filename.lower()
    return any(name.endswith("." + ext) for ext in VIDEO_EXTENSIONS)


@dataclass
class SequenceValidation:
    valid: bool
    match_id: str | None
    files: list[ParsedFilename]
    errors: list[str]
    warnings: list[str]


def validate_file_set(parsed: list[ParsedFilename]) -> SequenceValidation:
    """Enforce §4.1 rules 2-3: consistent match_id, unique & contiguous sequence."""
    errors: list[str] = []
    warnings: list[str] = []

    match_ids = {p.match_id for p in parsed}
    match_id = next(iter(match_ids)) if len(match_ids) == 1 else None
    if len(match_ids) > 1:
        errors.append(
            f"multiple match_id values found in directory: {sorted(match_ids)}"
        )

    seen: dict[int, ParsedFilename] = {}
    for p in parsed:
        if p.sequence in seen:
            errors.append(
                f"duplicate sequence {p.sequence:03d}: "
                f"{p.filename} and {seen[p.sequence].filename}"
            )
        else:
            seen[p.sequence] = p

    if seen:
        sequences = sorted(seen)
        if sequences[0] != 1 and not (len(match_ids) > 1):
            warnings.append(f"sequence does not start at 001 (first={sequences[0]:03d})")
        # Detect gaps.
        for i in range(1, len(sequences)):
            prev, cur = sequences[i - 1], sequences[i]
            if cur != prev + 1:
                errors.append(f"sequence gap between {prev:03d} and {cur:03d}")

    files = sorted(seen.values(), key=lambda p: p.sequence)
    valid = not errors
    return SequenceValidation(
        valid=valid,
        match_id=match_id,
        files=files,
        errors=errors,
        warnings=warnings,
    )


def assert_valid(parsed: list[ParsedFilename]) -> SequenceValidation:
    """Like validate_file_set but raises for hard errors (used at task creation)."""
    res = validate_file_set(parsed)
    if not res.valid:
        # Translate to the most relevant error code.
        msg = "; ".join(res.errors)
        if "duplicate sequence" in msg:
            raise DuplicateSequenceError(msg)
        if "sequence gap" in msg:
            raise VideoSequenceGapError(msg)
        if "match_id" in msg:
            raise InvalidVideoFilenameError(msg)
        raise InvalidVideoFilenameError(msg)
    return res
