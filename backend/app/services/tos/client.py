"""Thin wrapper around the official Volcano TOS SDK (design doc §7.1).

All TOS operations go through ``TosStorageClient`` so that tests can inject a
fake client and so SDK upgrades only touch this file. The real ``tos`` package
is imported lazily to keep the module importable without credentials.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterator

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)


class TosObject:
    """Normalized TOS object metadata shared by real + fake clients."""

    def __init__(self, key: str, size: int, etag: str | None = None):
        self.key = key
        self.size = size
        self.etag = etag


def _build_real_client() -> Any:
    import tos  # type: ignore[import-untyped]

    if not settings.tos_access_key or not settings.tos_secret_key:
        raise RuntimeError("TOS_ACCESS_KEY/TOS_SECRET_KEY are not configured")
    return tos.TosClientV2(
        ak=settings.tos_access_key,
        sk=settings.tos_secret_key,
        endpoint=settings.tos_endpoint,
        region=settings.tos_region,
    )


class TosStorageClient:
    """Application-level TOS client.

    Pass ``client=`` to inject a fake for tests. When omitted, the real SDK
    client is built on first use.
    """

    def __init__(self, client: Any | None = None) -> None:
        self._client: Any | None = client

    @property
    def sdk(self) -> Any:
        if self._client is None:
            self._client = _build_real_client()
        return self._client

    def list_objects(self, bucket: str, prefix: str) -> Iterator[TosObject]:
        """Page through ``list_objects_type2`` and yield normalized objects.

        Skips directory placeholder objects (keys ending with ``/``).
        """
        continuation_token: str | None = None
        while True:
            resp = self.sdk.list_objects_type2(
                bucket, prefix=prefix, continuation_token=continuation_token
            )
            contents = getattr(resp, "contents", None) or []
            for obj in contents:
                key = getattr(obj, "key", None)
                if not key or key.endswith("/"):
                    continue
                size = int(getattr(obj, "size", 0) or 0)
                yield TosObject(key=key, size=size, etag=getattr(obj, "etag", None))
            is_truncated = getattr(resp, "is_truncated", False)
            continuation_token = getattr(resp, "next_continuation_token", None)
            if not is_truncated or not continuation_token:
                break

    def head_object(self, bucket: str, key: str) -> TosObject:
        resp = self.sdk.head_object(bucket, key)
        size = int(getattr(resp, "content_length", 0) or 0)
        return TosObject(key=key, size=size, etag=getattr(resp, "etag", None))

    def get_object_to_file(self, bucket: str, key: str, local_path: str) -> str:
        self.sdk.get_object_to_file(bucket, key, local_path)
        return local_path

    def put_object_from_file(self, bucket: str, key: str, local_path: str) -> Any:
        return self.sdk.put_object_from_file(bucket, key, local_path)

    def put_object(self, bucket: str, key: str, content: bytes = b"") -> Any:
        """Upload bytes content directly to TOS."""
        import io
        return self.sdk.put_object(bucket, key, content=io.BytesIO(content))

    def prefix_exists(self, bucket: str, prefix: str) -> bool:
        """Check if any objects exist under the given prefix."""
        if not prefix:
            return True
        normalized = prefix.rstrip("/") + "/"
        resp = self.sdk.list_objects_type2(bucket, prefix=normalized, max_keys=1)
        contents = getattr(resp, "contents", None) or []
        return len(contents) > 0

    def delete_object(self, bucket: str, key: str) -> Any:
        return self.sdk.delete_object(bucket, key)


@dataclass
class DerivedLocation:
    bucket: str
    key: str

    @property
    def uri(self) -> str:
        return f"tos://{self.bucket}/{self.key}"


def derived_object_key(task_id: str, filename: str) -> str:
    """Build a derived-object key under the configured prefix (§7.3).

    Derived objects (transcoded MP4 files) are stored under derived/ subfolder
    within the configured prefix to keep them separate from uploads.
    """
    base = settings.tos_prefix.strip("/")
    if base:
        return f"{base}/derived/{task_id}/{filename}"
    return f"derived/{task_id}/{filename}"
