"""Startup tasks and retention purge (docs §8.4)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, select, update

from app.core.config import get_settings
from app.core.logging import get_logger
from app.db import models as m
from app.db.session import SessionLocal
from app.services import accounts

log = get_logger("nexus.maintenance")


def bootstrap_admin() -> None:
    s = get_settings()
    if not s.bootstrap_admin_email or not s.bootstrap_admin_password:
        return
    with SessionLocal() as db:
        if db.execute(select(m.User).where(m.User.role == "admin")).first():
            return
        if db.execute(select(m.User).where(m.User.email == s.bootstrap_admin_email.lower())).first():
            return
        accounts.create_user(db, s.bootstrap_admin_email, s.bootstrap_admin_password.get_secret_value(),
                             "Administrator", "admin")
        log.info("bootstrap admin created")


def purge_retention() -> dict[str, Any]:
    s = get_settings()
    now = datetime.now(UTC)
    with SessionLocal() as db:
        a = db.execute(delete(m.AuditLog).where(m.AuditLog.created_at < now - timedelta(days=s.retention_audit_days)))
        ip = db.execute(update(m.AuditLog).where(m.AuditLog.created_at < now - timedelta(days=s.retention_ip_days),
                                                 m.AuditLog.client_ip.is_not(None)).values(client_ip=None))
        cut = now - timedelta(days=s.retention_payload_days)
        t = db.execute(update(m.ToolInvocation).where(m.ToolInvocation.created_at < cut,
                                                      m.ToolInvocation.arguments.is_not(None))
                       .values(arguments=None, result=None))
        st = db.execute(update(m.AgentStep).where(m.AgentStep.started_at < cut, m.AgentStep.output.is_not(None))
                        .values(output=None))
        old_tools = db.execute(delete(m.ToolInvocation).where(
            m.ToolInvocation.created_at < now - timedelta(days=s.retention_audit_days)))
        db.commit()
        rc = lambda r: int(getattr(r, "rowcount", 0) or 0)  # noqa: E731
        return {"audit_deleted": rc(a), "ip_nulled": rc(ip), "tool_payloads_nulled": rc(t),
                "step_payloads_nulled": rc(st), "tool_rows_deleted": rc(old_tools)}
