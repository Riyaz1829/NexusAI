from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.api.deps import get_principal
from app.core.config import get_settings
from app.core.principal import Principal
from app.db import models as m
from app.db.session import get_db
from app.llm.gateway import llm_status
from app.rag.calibration import active_threshold
from app.rag.embeddings import active_model_name
from app.rag.vectorstore import collection_name

router = APIRouter(tags=["system"])


@router.get("/health")
def health(db: Session = Depends(get_db)) -> dict[str, Any]:
    db.execute(text("SELECT 1"))
    return {"status": "ok"}


@router.get("/system/status")
def status(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> dict[str, Any]:
    s = get_settings()
    chroma: dict[str, Any] = {"collection": collection_name()}
    try:
        from app.rag import vectorstore

        chroma["vectors"] = vectorstore.collection().count()
        chroma["ok"] = True
    except Exception as exc:
        chroma.update(ok=False, error=exc.__class__.__name__)
    return {"database": {"ok": True, "dialect": db.get_bind().dialect.name},
            "llm": llm_status(), "embeddings": {"provider": s.embedding_provider, "model": active_model_name()},
            "vector_store": chroma, "rag_threshold": active_threshold(),
            "limits": {"max_upload_mb": s.max_upload_mb, "agent_max_steps": s.agent_max_steps,
                       "agent_step_timeout_seconds": s.agent_step_timeout_seconds},
            "environment": s.env, "insecure_default_secrets": s.is_insecure_default}


def _count(db: Session, model: Any, owner: int, *conds: Any) -> int:
    return int(db.execute(select(func.count()).select_from(model).where(model.owner_id == owner, *conds)).scalar() or 0)


@router.get("/overview")
def overview(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> dict[str, Any]:
    o = p.owner_id
    since = datetime.now(UTC) - timedelta(days=14)
    days = [(since + timedelta(days=i + 1)).date().isoformat() for i in range(14)]

    def per_day(model: Any, col: Any, *conds: Any) -> list[int]:
        rows = db.execute(select(col, model.owner_id).where(model.owner_id == o, col >= since, *conds)).all()
        counts = {d: 0 for d in days}
        for (ts, _) in rows:
            key = ts.date().isoformat()
            if key in counts:
                counts[key] += 1
        return [counts[d] for d in days]

    tool_rows = db.execute(select(m.ToolInvocation.tool_name, func.count()).where(
        m.ToolInvocation.actor_user_id == p.user_id).group_by(m.ToolInvocation.tool_name)).all()
    recent_runs = db.execute(select(m.AgentRun).where(m.AgentRun.owner_id == o)
                             .order_by(m.AgentRun.id.desc()).limit(6)).scalars()
    recent_reports = db.execute(select(m.Report).where(m.Report.owner_id == o).order_by(m.Report.id.desc()).limit(5)).scalars()
    best = db.execute(select(m.MLModel).where(m.MLModel.owner_id == o, m.MLModel.status == "ready")
                      .order_by(m.MLModel.id.desc()).limit(8)).scalars()
    activity: list[dict[str, Any]] = []
    for d in db.execute(select(m.Dataset).where(m.Dataset.owner_id == o).order_by(m.Dataset.id.desc()).limit(6)).scalars():
        activity.append({"type": "dataset", "id": d.id, "title": f"{d.name} v{d.version}",
                         "detail": f"{d.row_count:,} rows", "at": d.created_at.isoformat()})
    for doc in db.execute(select(m.Document).where(m.Document.owner_id == o).order_by(m.Document.id.desc()).limit(6)).scalars():
        activity.append({"type": "document", "id": doc.id, "title": doc.filename, "detail": doc.status,
                         "at": doc.updated_at.isoformat()})
    for x in db.execute(select(m.MLModel).where(m.MLModel.owner_id == o).order_by(m.MLModel.id.desc()).limit(6)).scalars():
        activity.append({"type": "model", "id": x.id, "title": f"{x.name} v{x.version}", "detail": x.status,
                         "at": x.created_at.isoformat()})
    activity.sort(key=lambda a: a["at"], reverse=True)
    return {
        "counts": {"datasets": _count(db, m.Dataset, o), "documents": _count(db, m.Document, o, m.Document.status == "indexed"),
                   "models": _count(db, m.MLModel, o, m.MLModel.status == "ready"), "agent_runs": _count(db, m.AgentRun, o),
                   "reports": _count(db, m.Report, o),
                   "pending_approvals": int(db.execute(select(func.count()).select_from(m.ApprovalRequest)
                                                       .join(m.AgentRun, m.AgentRun.id == m.ApprovalRequest.run_id)
                                                       .where(m.AgentRun.owner_id == o,
                                                              m.ApprovalRequest.status == "pending")).scalar() or 0)},
        "series": {"days": days, "datasets": per_day(m.Dataset, m.Dataset.created_at),
                   "documents": per_day(m.Document, m.Document.created_at),
                   "models": per_day(m.MLModel, m.MLModel.created_at),
                   "agent_runs": per_day(m.AgentRun, m.AgentRun.started_at)},
        "tool_usage": [{"tool": t, "count": int(c)} for t, c in tool_rows],
        "recent_runs": [{"id": r.id, "request": r.request, "status": r.status, "started_at": r.started_at.isoformat(),
                         "steps": r.step_count} for r in recent_runs],
        "recent_reports": [{"id": r.id, "title": r.title, "kind": r.kind, "created_at": r.created_at.isoformat()}
                           for r in recent_reports],
        "models": [{"id": x.id, "name": x.name, "version": x.version, "task": x.task_type, "algorithm": x.algorithm,
                    "metric": (x.metrics_summary or {}).get("headline_metric"),
                    "value": (x.metrics_summary or {}).get("value")} for x in best],
        "activity": activity[:12],
    }


@router.get("/notifications")
def notifications(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    o = p.owner_id
    out: list[dict[str, Any]] = []
    for a, r in db.execute(select(m.ApprovalRequest, m.AgentRun).join(m.AgentRun, m.AgentRun.id == m.ApprovalRequest.run_id)
                           .where(m.AgentRun.owner_id == o, m.ApprovalRequest.status == "pending").limit(10)):
        out.append({"kind": "approval", "level": "action", "title": f"Approval needed: {a.action}",
                    "detail": r.request[:120], "link": f"/agents?run={r.id}", "at": a.created_at.isoformat()})
    for doc in db.execute(select(m.Document).where(m.Document.owner_id == o, m.Document.status == "failed")
                          .order_by(m.Document.updated_at.desc()).limit(5)).scalars():
        out.append({"kind": "document", "level": "error", "title": f"Indexing failed: {doc.filename}",
                    "detail": (doc.error or "")[:160], "link": "/documents", "at": doc.updated_at.isoformat()})
    for x in db.execute(select(m.MLModel).where(m.MLModel.owner_id == o, m.MLModel.status.in_(["failed", "corrupted"]))
                        .order_by(m.MLModel.id.desc()).limit(5)).scalars():
        out.append({"kind": "model", "level": "error", "title": f"Model {x.status}: {x.name}",
                    "detail": (x.error or "")[:160], "link": f"/ml?model={x.id}", "at": x.created_at.isoformat()})
    for r in db.execute(select(m.AgentRun).where(m.AgentRun.owner_id == o, m.AgentRun.finished_at.is_not(None))
                        .order_by(m.AgentRun.id.desc()).limit(5)).scalars():
        out.append({"kind": "run", "level": "info" if r.status == "completed" else "warning",
                    "title": f"Agent run {r.status.replace('_', ' ')}", "detail": r.request[:120],
                    "link": f"/agents?run={r.id}", "at": (r.finished_at or r.started_at).isoformat()})
    out.sort(key=lambda n: n["at"], reverse=True)
    return out[:20]
