"""Ark (Volcano Engine) video client wrapper (design doc §7.3, §9.1).

Wraps ``volcenginesdkarkruntime.AsyncArk`` for the Files API (TOS URI
registration + preprocessing) and the Responses API (streaming video
analysis), mapping SDK exceptions to application errors.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from volcenginesdkarkruntime import AsyncArk
from volcenginesdkarkruntime._exceptions import (
    ArkAPIConnectionError,
    ArkAPIStatusError,
    ArkAPITimeoutError,
    ArkAuthenticationError,
    ArkError,
    ArkNotFoundError,
    ArkPermissionDeniedError,
    ArkRateLimitError,
)
from volcenginesdkarkruntime.types.responses.response_completed_event import (
    ResponseCompletedEvent,
)
from volcenginesdkarkruntime.types.responses.response_error_event import (
    ResponseErrorEvent,
)
from volcenginesdkarkruntime.types.responses.response_failed_event import (
    ResponseFailedEvent,
)
from volcenginesdkarkruntime.types.responses.response_incomplete_event import (
    ResponseIncompleteEvent,
)
from volcenginesdkarkruntime.types.responses.response_text_delta_event import (
    ResponseTextDeltaEvent,
)

from app.core.config import settings
from app.core.errors import (
    ArkFileProcessingFailedError,
    ArkFileRegistrationFailedError,
    ArkModelNotAvailableError,
    ArkRateLimitedError,
)
from app.core.logging import get_logger
from app.services.tos.uri import parse_tos_uri

logger = get_logger(__name__)


@dataclass
class FileResult:
    file_id: str
    status: str = "unknown"


@dataclass
class AnalyzeResult:
    text: str
    usage: dict[str, Any] = field(default_factory=dict)
    request_id: str | None = None


def build_preprocess_config() -> dict[str, Any]:
    """Translate the configured preprocess mode into the Files API payload."""
    mode = settings.ark_video_preprocess_mode
    if mode == "fps":
        return {"video": {"fps": settings.ark_video_fps}}
    return {
        "video": {
            "max_video_tokens": settings.ark_max_video_tokens,
            "min_frames": settings.ark_min_frames,
        }
    }


def _expire_at() -> int:
    """Unix timestamp at which the registered file should expire."""
    return int(time.time()) + settings.ark_file_ttl_days * 86400


class ArkVideoClient:
    """Async Ark client backed by ``AsyncArk``.

    Pass ``client=`` to inject a fake for tests.
    """

    def __init__(self, client: Any | None = None) -> None:
        self._client: Any | None = client

    @property
    def _ark(self) -> Any:
        if self._client is None:
            self._client = AsyncArk(
                base_url=settings.ark_base_url,
                api_key=settings.ark_api_key,
            )
        return self._client

    async def register_file(
        self,
        tos_uri: str,
        preprocess_config: dict[str, Any] | None = None,
    ) -> FileResult:
        """Register a TOS-hosted video with the Ark Files API for preprocessing.

        The video is referenced by its ``tos://`` URI; Ark reads it directly
        from TOS, so no local download or multipart upload is needed.
        """
        cfg = preprocess_config or build_preprocess_config()
        parsed = parse_tos_uri(tos_uri)
        try:
            file_obj = await self._ark.files.create(
                url=tos_uri,
                purpose="user_data",
                tos={
                    "bucket": parsed.bucket,
                    "prefix": settings.ark_file_storage_prefix,
                },
                preprocess_configs=cfg,
                expire_at=_expire_at(),
            )
        except ArkError as e:
            _classify_ark_error(e, "file registration")

        return FileResult(file_id=file_obj.id, status=file_obj.status)

    async def wait_for_processing(
        self, file_id: str, max_wait: int = 600, poll_interval: float = 3.0
    ) -> FileResult:
        """Wait until the file reaches an active state or fails."""
        try:
            file_obj = await self._ark.files.wait_for_processing(
                file_id,
                poll_interval=poll_interval,
                max_wait_seconds=max_wait,
            )
        except ArkError as e:
            _classify_ark_error(e, "file processing")

        if file_obj.status == "failed":
            raise ArkFileProcessingFailedError(
                f"file {file_id} processing failed: {getattr(file_obj.error, 'message', '')}"
            )
        return FileResult(file_id=file_obj.id, status=file_obj.status)

    async def analyze(
        self,
        file_id: str,
        prompt: str,
        *,
        model_id: str | None = None,
    ) -> AnalyzeResult:
        """Call the Responses API with streaming and accumulate text."""
        try:
            stream = await self._ark.responses.create(
                model=model_id or settings.ark_model_id,
                input=[
                    {
                        "role": "user",
                        "content": [
                            {"type": "input_video", "file_id": file_id},
                            {"type": "input_text", "text": prompt},
                        ],
                    }
                ],
                stream=True,
            )
        except ArkError as e:
            _classify_ark_error(e, "model invocation")
        return await self._consume_stream(stream, file_id)

    async def _consume_stream(self, stream: Any, file_id: str) -> AnalyzeResult:
        """Iterate Responses API stream events and accumulate text + usage."""
        text_parts: list[str] = []
        usage: dict[str, Any] = {}
        request_id: str | None = None

        async for event in stream:
            if isinstance(event, ResponseTextDeltaEvent):
                text_parts.append(event.delta or "")
            elif isinstance(event, ResponseCompletedEvent):
                request_id = event.response.id
                if event.response.usage is not None:
                    usage = event.response.usage.model_dump()
            elif isinstance(event, (ResponseFailedEvent, ResponseIncompleteEvent)):
                raise ArkFileProcessingFailedError(
                    f"ark model invocation failed for {file_id}: "
                    f"{getattr(event, 'type', 'unknown')}"
                )
            elif isinstance(event, ResponseErrorEvent):
                raise ArkFileProcessingFailedError(
                    f"ark model invocation error for {file_id}: "
                    f"{getattr(event, 'message', '') or getattr(event, 'type', 'error')}"
                )

        return AnalyzeResult(
            text="".join(text_parts), usage=usage, request_id=request_id
        )


def _classify_ark_error(exc: ArkError, stage: str) -> None:
    """Map SDK exceptions to AppError subclasses; raise, never return."""
    msg = str(exc)

    if isinstance(exc, ArkRateLimitError):
        raise ArkRateLimitedError(f"ark {stage} rate-limited: {msg}")
    if isinstance(exc, (ArkAuthenticationError, ArkPermissionDeniedError)):
        raise ArkModelNotAvailableError(f"ark {stage} unauthorized: {msg}")
    if isinstance(exc, (ArkAPITimeoutError, ArkAPIConnectionError)):
        # Transient network failures — retryable.
        if stage == "file registration":
            raise ArkFileRegistrationFailedError(f"ark {stage} network error: {msg}")
        if stage == "file processing":
            raise ArkFileProcessingFailedError(f"ark {stage} network error: {msg}")
        raise ArkFileRegistrationFailedError(f"ark {stage} network error: {msg}")

    if isinstance(exc, ArkAPIStatusError):
        status = getattr(exc, "status_code", None)
        body = getattr(exc, "body", None)
        body_text = str(body) if body is not None else msg
        low = body_text.lower()
        if status == 429 or "rate" in low or "throttl" in low:
            raise ArkRateLimitedError(f"ark {stage} rate-limited (HTTP {status}): {body_text[:200]}")
        if status in (401, 403) or "permission" in low or "denied" in low:
            raise ArkModelNotAvailableError(
                f"ark {stage} unauthorized (HTTP {status}): {body_text[:200]}"
            )
        if "model" in low and ("not" in low or "unavailable" in low):
            raise ArkModelNotAvailableError(
                f"ark {stage} model unavailable (HTTP {status}): {body_text[:200]}"
            )

    if isinstance(exc, ArkNotFoundError):
        raise ArkFileProcessingFailedError(f"ark {stage} not found: {msg}")

    if stage == "file registration":
        raise ArkFileRegistrationFailedError(f"ark {stage} failed: {msg}")
    if stage == "file processing":
        raise ArkFileProcessingFailedError(f"ark {stage} failed: {msg}")
    raise ArkFileRegistrationFailedError(f"ark {stage} failed: {msg}")
