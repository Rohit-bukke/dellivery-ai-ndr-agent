"""Structured JSON logging with mandatory PII redaction."""

from __future__ import annotations

import json
import logging
import sys
from datetime import UTC, datetime
from typing import Any

from app.security.pii import PIIRedactor, default_pii_redactor

_STANDARD_RECORD_ATTRS = frozenset(
    {
        "name",
        "msg",
        "args",
        "levelname",
        "levelno",
        "pathname",
        "filename",
        "module",
        "exc_info",
        "exc_text",
        "stack_info",
        "lineno",
        "funcName",
        "created",
        "msecs",
        "relativeCreated",
        "thread",
        "threadName",
        "processName",
        "process",
        "message",
        "asctime",
        "taskName",
    }
)


class PIIRedactionFilter(logging.Filter):
    """Logging filter that scrubs PII from log messages and extra attributes."""

    def __init__(self, redactor: PIIRedactor | None = None) -> None:
        super().__init__()
        self._redactor = redactor or default_pii_redactor

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            rendered = record.getMessage()
        except Exception:
            rendered = str(record.msg)
        record.msg = self._redactor.redact_text(rendered)
        record.args = ()

        for key in list(record.__dict__.keys()):
            if key in _STANDARD_RECORD_ATTRS:
                continue
            record.__dict__[key] = self._redactor.redact_payload(record.__dict__[key])
        return True


class RedactingJSONFormatter(logging.Formatter):
    """Emit structured JSON log lines with all PII scrubbed."""

    def __init__(self, redactor: PIIRedactor | None = None) -> None:
        super().__init__()
        self._redactor = redactor or default_pii_redactor

    def format(self, record: logging.LogRecord) -> str:
        message = self._redactor.redact_text(record.getMessage())
        payload: dict[str, Any] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": message,
        }
        extras: dict[str, Any] = {}
        for key, value in record.__dict__.items():
            if key not in _STANDARD_RECORD_ATTRS:
                extras[key] = value
        if extras:
            payload["extra"] = self._redactor.redact_payload(extras)
        if record.exc_info:
            payload["exception"] = self._redactor.redact_text(self.formatException(record.exc_info))
        return json.dumps(payload, ensure_ascii=False, default=str)


def configure_logging(level: str = "INFO") -> None:
    """Configure root logger with PII-redacting structured JSON output."""
    root = logging.getLogger()
    root.setLevel(level.upper())
    root.handlers.clear()

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(RedactingJSONFormatter())
    handler.addFilter(PIIRedactionFilter())
    root.addHandler(handler)
