"""Structured logging and secret-redaction tests."""
from __future__ import annotations

import json
import logging

from app.core.logging import JsonFormatter


def test_json_formatter_keeps_context_and_redacts_secrets() -> None:
    record = logging.LogRecord(
        "test",
        logging.INFO,
        __file__,
        1,
        "request api_key=%s url=%s",
        (
            "top-secret",
            "https://example.test/video?X-Tos-Signature=sig&safe=yes",
        ),
        None,
    )
    record.task_id = "task-1"
    record.error = "TOS_SECRET_KEY=also-secret"

    payload = json.loads(JsonFormatter().format(record))

    assert "top-secret" not in payload["message"]
    assert "X-Tos-Signature" not in payload["message"]
    assert payload["task_id"] == "task-1"
    assert payload["context"]["error"] == "TOS_SECRET_KEY=***"
