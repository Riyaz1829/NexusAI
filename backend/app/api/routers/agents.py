from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents import specialists as sp
from app.agents import supervisor
from app.agents.tools import TOOLS
from app.api.deps import limit, require, require_human
from app.core.errors import Forbidden
from app.core.principal import Principal
from app.db import models as m
from app.db.ownership import get_owned, owned_select
from app.db.session import get_db
from app.schemas.common import RunIn
from app.services.audit import audit

router = APIRouter(tags=["agents"])


@router.get("/agents")
def roster(p: Principal = Depends(require("agents:read"))) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = [{"name": "supervisor", "label": "Supervisor", "role": "orchestrator",
            "description": "Interprets the request, plans steps, delegates to specialists, enforces limits and "
                           "approvals, and validates results.", "tools": [], "params_schema": None}]
    for name, spec in sp.AGENTS.items():
        out.append({"name": name, "label": spec["label"], "role": "specialist", "description": spec["description"],
                    "tools": [{"name": t, "consequential": TOOLS[t].consequential, "scope": TOOLS[t].scope}
                              for t in spec["tools"]],
                    "params_schema": spec["params"].model_json_schema()})
    return out


def _run_dict(db: Session, run: m.AgentRun, full: bool = False) -> dict[str, Any]:
    d: dict[str, Any] = {"id": run.id, "request": run.request, "status": run.status, "source": run.source,
                         "step_count": run.step_count, "started_at": run.started_at.isoformat(),
                         "finished_at": run.finished_at.isoformat() if run.finished_at else None,
                         "planner": (run.plan or {}).get("planner"), "error": run.error, "request_id": run.request_id}
    if full:
        d["plan"] = {k: v for k, v in (run.plan or {}).items() if k != "results"}
        d["final_output"] = run.final_output
        d["context"] = run.context
        d["steps"] = [{"id": s.id, "position": s.position, "agent": s.agent_name, "status": s.status,
                       "input": s.input, "output": s.output, "error": s.error, "duration_ms": s.duration_ms,
                       "started_at": s.started_at.isoformat() if s.started_at else None}
                      for s in db.execute(select(m.AgentStep).where(m.AgentStep.run_id == run.id)
                                          .order_by(m.AgentStep.id)).scalars()]
        d["tool_calls"] = [{"id": t.id, "step_id": t.step_id, "tool": t.tool_name, "source": t.source,
                            "success": t.success, "error": t.error, "duration_ms": t.duration_ms,
                            "arguments": t.arguments, "result": t.result, "created_at": t.created_at.isoformat()}
                           for t in db.execute(select(m.ToolInvocation).where(m.ToolInvocation.run_id == run.id)
                                               .order_by(m.ToolInvocation.id)).scalars()]
        d["approvals"] = [{"id": a.id, "action": a.action, "details": a.details, "status": a.status,
                           "step_position": a.step_position, "decided_at": a.decided_at.isoformat() if a.decided_at else None}
                          for a in db.execute(select(m.ApprovalRequest).where(m.ApprovalRequest.run_id == run.id)).scalars()]
    return d


@router.post("/agents/runs", status_code=202)
def create_run(body: RunIn, p: Principal = Depends(require("agents:run")), _: None = Depends(limit("llm")),
               db: Session = Depends(get_db)) -> dict[str, Any]:
    run = supervisor.create_run(db, p, body.request, body.context)
    db.refresh(run)
    return _run_dict(db, run, full=True)


@router.get("/agents/runs")
def runs(p: Principal = Depends(require("agents:read")), db: Session = Depends(get_db),
         limit_: int = Query(50, ge=1, le=200, alias="limit")) -> list[dict[str, Any]]:
    rows = db.execute(owned_select(m.AgentRun, p).order_by(m.AgentRun.id.desc()).limit(limit_)).scalars()
    return [_run_dict(db, r) for r in rows]


@router.get("/agents/runs/{run_id}")
def run(run_id: int, p: Principal = Depends(require("agents:read")), db: Session = Depends(get_db)) -> dict[str, Any]:
    return _run_dict(db, get_owned(db, m.AgentRun, run_id, p), full=True)


@router.post("/agents/runs/{run_id}/cancel")
def cancel(run_id: int, p: Principal = Depends(require("agents:run")), db: Session = Depends(get_db)) -> dict[str, Any]:
    return _run_dict(db, supervisor.cancel(db, p, run_id))


@router.get("/approvals")
def approvals(status: str | None = "pending", p: Principal = Depends(require("agents:read")),
              db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    q = (select(m.ApprovalRequest, m.AgentRun).join(m.AgentRun, m.AgentRun.id == m.ApprovalRequest.run_id)
         .where(m.AgentRun.owner_id == p.owner_id).order_by(m.ApprovalRequest.id.desc()))
    if status:
        q = q.where(m.ApprovalRequest.status == status)
    return [{"id": a.id, "run_id": r.id, "request": r.request, "action": a.action, "details": a.details,
             "status": a.status, "created_at": a.created_at.isoformat()} for a, r in db.execute(q.limit(100))]


def _decide(approval_id: int, approve: bool, p: Principal, db: Session) -> dict[str, Any]:
    if p.role == "viewer":
        raise Forbidden("viewers cannot approve actions")
    ap = supervisor.decide(db, p, approval_id, approve)
    audit("agent.approval_" + ("approved" if approve else "rejected"), p, target_type="approval",
          target_id=ap.id, details={"run_id": ap.run_id, "action": ap.action})
    return {"id": ap.id, "status": ap.status, "run_id": ap.run_id}


@router.post("/approvals/{approval_id}/approve")
def approve(approval_id: int, p: Principal = Depends(require_human), db: Session = Depends(get_db)) -> dict[str, Any]:
    return _decide(approval_id, True, p, db)


@router.post("/approvals/{approval_id}/reject")
def reject(approval_id: int, p: Principal = Depends(require_human), db: Session = Depends(get_db)) -> dict[str, Any]:
    return _decide(approval_id, False, p, db)
