"""Structured JSON logging with request ids and redaction."""

from __future__ import annotations

import json
import logging
import sys
from datetime import UTC, datetime

from app.core.context import actor_var, request_id_var
from app.core.redaction import redact, redact_string


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": datetime.now(UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "request_id": request_id_var.get(),
            "actor": actor_var.get(),
            "event": redact_string(record.getMessage()),
        }
        extra = getattr(record, "data", None)
        if extra is not None:
            payload["data"] = redact(extra)
        if record.exc_info:
            payload["exc"] = redact_string(self.formatException(record.exc_info))
        return json.dumps(payload, default=str)


def configure_logging(level: str = "INFO") -> None:
    root = logging.getLogger()
    if any(isinstance(h.formatter, JsonFormatter) for h in root.handlers):
        return
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root.handlers = [handler]
    root.setLevel(level)
    for noisy in ("httpx", "httpcore", "chromadb", "sentence_transformers", "urllib3"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)
