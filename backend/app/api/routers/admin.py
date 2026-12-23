"""Admin endpoints. Cross-user access is limited to the exceptions in docs §7.2 and always audited."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import require_admin
from app.core.principal import Principal
from app.db import models as m
from app.db.ownership import NotFound
from app.db.session import get_db
from app.schemas.common import AdminUserIn, AdminUserPatch, ApiKeyOut, UserOut
from app.services import accounts, documents, maintenance
from app.services.audit import audit

router = APIRouter(prefix="/admin", tags=["admin"])


@router.get("/users", response_model=list[UserOut])
def users(p: Principal = Depends(require_admin), db: Session = Depends(get_db)):  # type: ignore[no-untyped-def]
    return list(db.execute(select(m.User).order_by(m.User.id)).scalars())


@router.post("/users", response_model=UserOut, status_code=201)
def create_user(body: AdminUserIn, p: Principal = Depends(require_admin), db: Session = Depends(get_db)) -> m.User:
    user = accounts.create_user(db, body.email, body.password, body.full_name, body.role, body.viewer_of_id)
    audit("admin.user_created", p, target_type="user", target_id=user.id, target_owner_id=user.id,
          details={"role": user.role})
    return user


@router.patch("/users/{user_id}", response_model=UserOut)
def patch_user(user_id: int, body: AdminUserPatch, p: Principal = Depends(require_admin),
               db: Session = Depends(get_db)) -> m.User:
    user = db.get(m.User, user_id)
    if user is None:
        raise NotFound("User")
    return accounts.update_user(db, p, user, body.role, body.is_active, body.viewer_of_id)


@router.get("/api-keys", response_model=list[ApiKeyOut])
def all_keys(p: Principal = Depends(require_admin), db: Session = Depends(get_db)):  # type: ignore[no-untyped-def]
    return list(db.execute(select(m.ApiKey).order_by(m.ApiKey.created_at.desc())).scalars())


@router.post("/api-keys/{key_id}/revoke", response_model=ApiKeyOut)
def revoke(key_id: int, p: Principal = Depends(require_admin), db: Session = Depends(get_db)):  # type: ignore[no-untyped-def]
    return accounts.revoke_api_key(db, p, key_id, reason="revoked by admin")


@router.get("/resources")
def resources(p: Principal = Depends(require_admin), db: Session = Depends(get_db)) -> dict[str, list[dict[str, Any]]]:
    """Metadata only (name, size, status, owner, dates). Never contents."""
    audit("admin.resources_listed", p, target_type="resources")
    return {
        "datasets": [{"id": d.id, "name": d.name, "version": d.version, "size_bytes": d.size_bytes,
                      "owner_id": d.owner_id, "created_at": d.created_at.isoformat()}
                     for d in db.execute(select(m.Dataset)).scalars()],
        "documents": [{"id": d.id, "filename": d.filename, "status": d.status, "size_bytes": d.size_bytes,
                       "owner_id": d.owner_id, "created_at": d.created_at.isoformat()}
                      for d in db.execute(select(m.Document)).scalars()],
        "models": [{"id": x.id, "name": x.name, "version": x.version, "status": x.status, "owner_id": x.owner_id,
                    "created_at": x.created_at.isoformat()} for x in db.execute(select(m.MLModel)).scalars()],
        "reports": [{"id": r.id, "title": r.title, "owner_id": r.owner_id, "created_at": r.created_at.isoformat()}
                    for r in db.execute(select(m.Report)).scalars()],
    }


@router.get("/audit-logs")
def audit_logs(p: Principal = Depends(require_admin), db: Session = Depends(get_db),
               event_type: str | None = None, request_id: str | None = None, actor_user_id: int | None = None,
               limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0)) -> list[dict[str, Any]]:
    q = select(m.AuditLog).order_by(m.AuditLog.id.desc())
    if event_type:
        q = q.where(m.AuditLog.event_type == event_type)
    if request_id:
        q = q.where(m.AuditLog.request_id == request_id)
    if actor_user_id:
        q = q.where(m.AuditLog.actor_user_id == actor_user_id)
    rows = db.execute(q.limit(limit).offset(offset)).scalars()
    return [{c.name: (getattr(r, c.name).isoformat() if c.name == "created_at" else getattr(r, c.name))
             for c in m.AuditLog.__table__.columns} for r in rows]


@router.get("/tool-invocations")
def tool_invocations(p: Principal = Depends(require_admin), db: Session = Depends(get_db),
                     limit: int = Query(100, ge=1, le=500)) -> list[dict[str, Any]]:
    """Metadata only: arguments and results are not returned across users."""
    rows = db.execute(select(m.ToolInvocation).order_by(m.ToolInvocation.id.desc()).limit(limit)).scalars()
    return [{"id": t.id, "tool_name": t.tool_name, "source": t.source, "success": t.success,
             "actor_user_id": t.actor_user_id, "api_key_id": t.api_key_id, "request_id": t.request_id,
             "duration_ms": t.duration_ms, "error": t.error, "created_at": t.created_at.isoformat()} for t in rows]


@router.post("/maintenance/purge")
def purge(p: Principal = Depends(require_admin)) -> dict[str, Any]:
    out = maintenance.purge_retention()
    audit("admin.retention_purge", p, details=out)
    return out


@router.post("/maintenance/reconcile")
def reconcile(fix: bool = False, p: Principal = Depends(require_admin)) -> dict[str, Any]:
    out = documents.reconcile(fix=fix)
    audit("admin.reconcile", p, details={k: v for k, v in out.items() if not isinstance(v, list)})
    return out
