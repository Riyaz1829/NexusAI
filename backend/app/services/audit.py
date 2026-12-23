"""Audit logging (docs §8.4). Writes in its own session so failures elsewhere never drop the record."""

from __future__ import annotations

from typing import Any

from app.core.context import current_request_id
from app.core.logging import get_logger
from app.core.principal import Principal
from app.core.redaction import truncate_json
from app.db import models as m
from app.db.session import SessionLocal

log = get_logger("nexus.audit")


def audit(
    event_type: str,
    principal: Principal | None = None,
    *,
    target_type: str | None = None,
    target_id: object = None,
    target_owner_id: int | None = None,
    details: dict[str, Any] | None = None,
    method: str | None = None,
    path: str | None = None,
    status_code: int | None = None,
    client_ip: str | None = None,
    user_agent: str | None = None,
    duration_ms: int | None = None,
    actor_user_id: int | None = None,
) -> None:
    row = m.AuditLog(
        request_id=current_request_id(),
        event_type=event_type,
        actor_type=principal.actor_type if principal else ("user" if actor_user_id else "system"),
        actor_user_id=principal.user_id if principal else actor_user_id,
        api_key_id=principal.api_key_id if principal else None,
        method=method,
        path=path[:300] if path else None,
        status_code=status_code,
        target_type=target_type,
        target_id=str(target_id) if target_id is not None else None,
        target_owner_id=target_owner_id,
        client_ip=client_ip,
        user_agent=(user_agent or "")[:300] or None,
        duration_ms=duration_ms,
        details=truncate_json(details or {}),
    )
    try:
        with SessionLocal() as db:
            db.add(row)
            db.commit()
    except Exception:  # never let audit failures break a request, but say so loudly
        log.exception("audit write failed", extra={"data": {"event_type": event_type}})
