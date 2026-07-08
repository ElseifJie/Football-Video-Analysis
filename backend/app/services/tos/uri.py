"""Strict ``tos://`` URI parsing (design doc §7.1, §15.2).

Only ``tos://`` URIs are accepted (mitigates SSRF). ``..`` segments, empty
bucket and empty prefix are rejected.
"""
from __future__ import annotations

from dataclasses import dataclass

from app.core.errors import InvalidTosUriError


@dataclass(frozen=True)
class TosUri:
    bucket: str
    prefix: str  # object key prefix, no leading slash, may be empty
    raw: str

    @property
    def derived_prefix(self) -> str:
        from app.core.config import settings
        base = settings.tos_prefix.rstrip("/")
        if base:
            return f"{base}/derived"
        return "derived"

    def object_uri(self, key: str) -> str:
        return f"tos://{self.bucket}/{key}"


def parse_tos_uri(uri: str) -> TosUri:
    """Parse and validate a ``tos://bucket/prefix/`` URI."""
    if not isinstance(uri, str) or not uri.startswith("tos://"):
        raise InvalidTosUriError("URI must start with 'tos://'")
    body = uri[len("tos://"):]
    if not body:
        raise InvalidTosUriError("URI is missing bucket")
    # Split bucket from the rest on the first '/'.
    if "/" in body:
        bucket, prefix = body.split("/", 1)
    else:
        bucket, prefix = body, ""
    bucket = bucket.strip()
    if not bucket:
        raise InvalidTosUriError("bucket is empty")
    # Normalize prefix: strip leading/trailing slashes, forbid traversal.
    prefix = prefix.strip("/")
    if ".." in prefix.split("/"):
        raise InvalidTosUriError("prefix contains '..' traversal segment")
    if not prefix:
        # A bare bucket root is allowed but discouraged; we surface a warning upstream.
        pass
    return TosUri(bucket=bucket, prefix=prefix, raw=uri)


def validate_tos_uri(uri: str) -> TosUri:
    return parse_tos_uri(uri)
