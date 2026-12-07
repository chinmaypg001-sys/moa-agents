"""Structured JSON logging with investigation correlation and secret redaction."""

from contextvars import ContextVar
from datetime import datetime, timezone
import json
import logging
import re
import sys
from typing import Any, Iterable

investigation_id_ctx: ContextVar[str | None] = ContextVar(
    "investigation_id", default=None
)

_SECRET_PATTERNS = (
    re.compile(r"(Bearer\s+)[A-Za-z0-9\-._~+/]+=*", re.IGNORECASE),
    re.compile(r"\bsk-[A-Za-z0-9\-_]{12,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z\-_]{16,}\b"),
    re.compile(r"\bAQ\.[0-9A-Za-z\-_]{16,}\b"),
    re.compile(r"([?&](?:key|api_key)=)[^&\s]+", re.IGNORECASE),
)

_RESERVED_RECORD_FIELDS = {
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


class SecretRedactor:
    """Redacts known API keys and common credential patterns from strings."""

    def __init__(self, secrets: Iterable[str] = ()) -> None:
        self._secrets = sorted(
            {s for s in secrets if s and len(s) >= 6}, key=len, reverse=True
        )

    def redact(self, value: Any) -> Any:
        if isinstance(value, str):
            redacted = value
            for secret in self._secrets:
                if secret in redacted:
                    redacted = redacted.replace(secret, "[REDACTED]")
            for pattern in _SECRET_PATTERNS:
                if pattern.groups:
                    redacted = pattern.sub(r"\1[REDACTED]", redacted)
                else:
                    redacted = pattern.sub("[REDACTED]", redacted)
            return redacted
        if isinstance(value, dict):
            return {k: self.redact(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [self.redact(item) for item in value]
        return value


class StructuredJsonFormatter(logging.Formatter):
    """Formats log records as single-line JSON with redaction and context."""

    def __init__(self, redactor: SecretRedactor) -> None:
        super().__init__()
        self._redactor = redactor

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(
                record.created, tz=timezone.utc
            ).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": self._redactor.redact(record.getMessage()),
        }

        inv_id = getattr(record, "investigation_id", None) or investigation_id_ctx.get()
        if inv_id:
            payload["investigation_id"] = inv_id

        for key, value in record.__dict__.items():
            if key in _RESERVED_RECORD_FIELDS or key.startswith("_"):
                continue
            if key == "investigation_id":
                continue
            payload[key] = self._redactor.redact(value)

        if record.exc_info:
            payload["exception"] = self._redactor.redact(
                self.formatException(record.exc_info)
            )

        return json.dumps(payload, default=str, ensure_ascii=False)


def configure_logging(log_level: str = "INFO", secrets: Iterable[str] = ()) -> None:
    """Configure root logger for structured JSON output without secret leaks."""
    redactor = SecretRedactor(secrets)
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(StructuredJsonFormatter(redactor))

    root_logger = logging.getLogger()
    root_logger.handlers.clear()
    root_logger.addHandler(handler)
    root_logger.setLevel(getattr(logging, log_level.upper(), logging.INFO))

    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    logging.getLogger("uvicorn.access").setLevel(logging.INFO)
