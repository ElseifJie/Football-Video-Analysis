"""Fake TOS & Ark clients for integration tests (design doc §18.2).

These stand in for the real SDKs so tests run without credentials or network.
"""
from __future__ import annotations

from dataclasses import dataclass, field


class FakeTosObject:
    def __init__(self, key: str, size: int):
        self.key = key
        self.size = size


class FakeListResponse:
    def __init__(self, contents: list[FakeTosObject], is_truncated: bool = False, token: str | None = None):
        self.contents = contents
        self.is_truncated = is_truncated
        self.next_continuation_token = token


class FakeTosClient:
    """In-memory TOS client. Pre-seed ``objects`` keyed by (bucket, key)."""

    def __init__(self) -> None:
        self.objects: dict[tuple[str, str], int] = {}
        self.puts: list[tuple[str, str]] = []
        self.deletes: list[tuple[str, str]] = []
        self.downloaded: list[tuple[str, str, str]] = []

    def add(self, bucket: str, key: str, size: int = 1000) -> None:
        self.objects[(bucket, key)] = size

    def list_objects_type2(self, bucket: str, prefix: str = "", continuation_token=None):  # noqa: ARG002
        matches = [FakeTosObject(k, s) for (b, k), s in self.objects.items() if b == bucket and k.startswith(prefix)]
        return FakeListResponse(matches, is_truncated=False)

    def head_object(self, bucket: str, key: str):
        size = self.objects.get((bucket, key), 0)
        obj = type("H", (), {"content_length": size, "etag": "fake"})()
        return obj

    def get_object_to_file(self, bucket: str, key: str, local_path: str):  # noqa: ARG002
        self.downloaded.append((bucket, key, local_path))
        with open(local_path, "wb") as f:
            f.write(b"FAKEAVI")

    def put_object_from_file(self, bucket: str, key: str, local_path: str):
        self.puts.append((bucket, key))
        self.objects[(bucket, key)] = 1

    def put_object(self, bucket: str, key: str, content: bytes = b""):
        self.puts.append((bucket, key))
        self.objects[(bucket, key)] = len(content)

    def prefix_exists(self, bucket: str, prefix: str) -> bool:
        if not prefix:
            return True
        normalized = prefix.rstrip("/") + "/"
        return any(k.startswith(normalized) for (b, k) in self.objects.keys() if b == bucket)

    def delete_object(self, bucket: str, key: str):
        self.deletes.append((bucket, key))
        self.objects.pop((bucket, key), None)


@dataclass
class FakeArkClient:
    """Fake Ark client returning a canned model output per file_id.

    Mirrors the ``ArkVideoClient`` interface: ``register_file`` (TOS URI),
    ``wait_for_processing``, ``analyze``.
    """

    canned_output: str = ""
    repair_output: str | None = None
    calls: list[str] = field(default_factory=list)
    _next_id: int = 0

    async def register_file(
        self,
        tos_uri: str,
        preprocess_config: dict | None = None,  # noqa: ARG002
    ):
        from app.services.ark.client import FileResult

        file_id = f"file-{self._next_id}"
        self._next_id += 1
        self.calls.append(f"register:{file_id}:{tos_uri}")
        return FileResult(file_id=file_id, status="active")

    async def wait_for_processing(self, file_id: str, max_wait: int = 600, poll_interval: float = 3.0):  # noqa: ARG002
        from app.services.ark.client import FileResult

        return FileResult(file_id=file_id, status="active")

    async def analyze(self, file_id: str, prompt: str, *, model_id: str | None = None):
        from app.services.ark.client import AnalyzeResult

        self.calls.append(f"analyze:{file_id}:{model_id}:{prompt[:40]}")
        output = self.canned_output
        if "修复" in prompt and self.repair_output is not None:
            output = self.repair_output
        return AnalyzeResult(
            text=output,
            usage={"total_tokens": 1},
            request_id=f"req-{file_id}",
        )
