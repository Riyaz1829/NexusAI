"""Redaction of secrets and sensitive values before anything is logged or stored in audit tables."""

from __future__ import annotations

import json
import re
from typing import Any

REDACTED = "[REDACTED]"
SENSITIVE_KEY = re.compile(r"(password|passwd|token|secret|api[_-]?key|authorization|cookie|pepper)", re.I)
API_KEY_PATTERN = re.compile(r"nxs_[A-Za-z0-9]+_[A-Za-z0-9_\-]{16,}")
JWT_PATTERN = re.compile(r"eyJ[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+")
BEARER_PATTERN = re.compile(r"(?i)bearer\s+[A-Za-z0-9_\-\.]+")
MAX_DEPTH = 8


def redact_string(value: str) -> str:
    value = API_KEY_PATTERN.sub(REDACTED, value)
    value = JWT_PATTERN.sub(REDACTED, value)
    return BEARER_PATTERN.sub("Bearer " + REDACTED, value)


def redact(value: Any, _depth: int = 0) -> Any:
    """Recursively redact a JSON-like structure. Never raises."""
    if _depth > MAX_DEPTH:
        return "[TRUNCATED-DEPTH]"
    try:
        if isinstance(value, dict):
            return {
                str(k): (REDACTED if SENSITIVE_KEY.search(str(k)) else redact(v, _depth + 1))
                for k, v in value.items()
            }
        if isinstance(value, (list, tuple)):
            return [redact(v, _depth + 1) for v in value]
        if isinstance(value, str):
            return redact_string(value)
        if value is None or isinstance(value, (int, float, bool)):
            return value
        return redact_string(str(value))
    except Exception:  # pragma: no cover - defensive
        return "[UNREDACTABLE]"


def truncate_json(value: Any, max_bytes: int = 2048) -> Any:
    """Redact, then truncate a payload for storage. Returns JSON-safe data."""
    safe = redact(value)
    try:
        text = json.dumps(safe, default=str)
    except (TypeError, ValueError):
        text = json.dumps(str(safe))
    if len(text.encode()) <= max_bytes:
        return json.loads(text)
    return {"_truncated": True, "preview": text[: max_bytes - 64]}
