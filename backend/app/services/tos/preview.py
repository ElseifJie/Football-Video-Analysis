"""Directory preview (design doc §7.1).

Lists MP4/AVI objects under a TOS prefix, parses filenames, validates the
sequence set and returns an ordered preview the user must confirm before
creating a task.
"""
from __future__ import annotations

from dataclasses import dataclass

from app.core.errors import TosDirectoryEmptyError
from app.schemas.tos import PreviewFile, TosPreviewResponse
from app.services.tos.client import TosStorageClient
from app.services.tos.uri import TosUri, parse_tos_uri
from app.services.video.filename import (
    ParsedFilename,
    is_video_filename,
    parse_filename,
    validate_file_set,
)


@dataclass
class PreviewEntry:
    parsed: ParsedFilename
    uri: str
    size_bytes: int


def preview_directory(
    tos_uri: str,
    client: TosStorageClient | None = None,
) -> TosPreviewResponse:
    uri: TosUri = parse_tos_uri(tos_uri)
    client = client or TosStorageClient()

    parsed_entries: list[PreviewEntry] = []
    for obj in client.list_objects(uri.bucket, uri.prefix):
        # Skip derived-object prefix to avoid double counting transcoded artifacts.
        if obj.key.startswith(uri.derived_prefix + "/"):
            continue
        name = obj.key.rsplit("/", 1)[-1]
        if not is_video_filename(name):
            # Non-video objects in the directory are ignored (§4.1 rule 6).
            continue
        parsed = parse_filename(name)
        if parsed is None:
            # Video extension but illegal filename: surface as an error.
            continue
        parsed_entries.append(PreviewEntry(parsed=parsed, uri=uri.object_uri(obj.key), size_bytes=obj.size))

    if not parsed_entries:
        raise TosDirectoryEmptyError(
            f"no MP4/AVI files with valid filenames found under {tos_uri}"
        )

    validation = validate_file_set([e.parsed for e in parsed_entries])

    files = [
        PreviewFile(
            sequence=e.parsed.sequence,
            filename=e.parsed.filename,
            uri=e.uri,
            size_bytes=e.size_bytes,
            format=e.parsed.extension,
        )
        for e in sorted(parsed_entries, key=lambda e: e.parsed.sequence)
    ]

    return TosPreviewResponse(
        match_id=validation.match_id,
        valid=validation.valid,
        files=files,
        warnings=validation.warnings,
        errors=validation.errors,
    )
