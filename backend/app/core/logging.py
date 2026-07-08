"""Structured JSON logging with sensitive value redaction.

Logs always carry ``timestamp``, ``level``, ``message`` and optional context
fields (``task_id``, ``video_id``, ``stage``, ``attempt_no``, ``request_id``).
Secrets (AK/SK, API key, Authorization, presigned query params) are masked.
"""
from __future__ import annotations

import json
import logging
import re
import sys
import time
from typing import Any

_SENSITIVE_KEYS = {
    "authorization",
    "api_key",
    "apikey",
    "ark_api_key",
    "tos_access_key",
    "tos_secret_key",
    "access_key",
    "secret_key",
    "password",
    "token",
}
_SENSITIVE_QUERY_PARAMS = {"X-Tos-Signature", "X-Tos-Credential", "X-Tos-Security-Token"}
_STANDARD_RECORD_KEYS = set(
    logging.LogRecord("", 0, "", 0, "", (), None).__dict__
) | {"message", "asctime"}
_SENSITIVE_TEXT = re.compile(
    r"(?i)\b(authorization|api[_-]?key|ark_api_key|tos_(?:access|secret)_key|"
    r"access_key|secret_key|password|token)\b(\s*[:=]\s*)([^\s,;&]+)"
)


def _redact_text(value: str) -> str:
    """Mask labelled secrets and remove TOS signing parameters from URLs."""
    value = _SENSITIVE_TEXT.sub(r"\1\2***", value)
    if "?" not in value or "://" not in value:
        return value
    base, _, qs = value.partition("?")
    sensitive = {name.lower() for name in _SENSITIVE_QUERY_PARAMS}
    kept = [
        pair
        for pair in qs.split("&")
        if pair.split("=", 1)[0].lower() not in sensitive
    ]
    return base + ("?" + "&".join(kept) if kept else "")


def _redact(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: ("***" if k.lower() in _SENSITIVE_KEYS else _redact(v)) for k, v in value.items()}
    if isinstance(value, list):
        return [_redact(v) for v in value]
    if isinstance(value, str):
        return _redact_text(value)
    return value


class JsonFormatter(logging.Formatter):
    """Emit log records as single-line JSON for structured log aggregation."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(record.created)),
            "level": record.levelname,
            "message": _redact_text(record.getMessage()),
            "logger": record.name,
        }
        for attr in ("task_id", "video_id", "stage", "attempt_no", "request_id"):
            val = getattr(record, attr, None)
            if val is not None:
                payload[attr] = val
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        context = {
            key: value
            for key, value in record.__dict__.items()
            if key not in _STANDARD_RECORD_KEYS
            and key not in payload
            and not key.startswith("_")
        }
        if context:
            payload["context"] = _redact(context)
        return json.dumps(payload, ensure_ascii=False, default=str)


def setup_logging(level: str = "INFO", *, clear_existing: bool = True) -> None:
    """Configure root logging with the JSON formatter.

    ``clear_existing=False`` keeps handlers already installed by the host
    process (e.g. Celery's worker logger) so logs reach the worker log file.
    Writes to stderr (not stdout) because stdout is block-buffered under
    nohup redirection, which would delay logs until the buffer flushes.
    """
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    if clear_existing:
        root.handlers.clear()
    # Avoid stacking duplicate handlers when called repeatedly.
    has_json = any(getattr(h, "_json_formatter", False) for h in root.handlers)
    if not has_json:
        handler._json_formatter = True  # type: ignore[attr-defined]
        root.addHandler(handler)
    root.setLevel(level.upper())
    # Quiet noisy libs.
    logging.getLogger("httpx").setLevel("WARNING")
    logging.getLogger("tos").setLevel("WARNING")
    logging.getLogger("celery").setLevel("WARNING")


def get_logger(name: str) -> logging.Logger:
    """Return a logger configured with the project's JSON formatter."""
    return logging.getLogger(name)
