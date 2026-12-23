"""Persistence of A2A tasks (docs §7, entity 17). Written by the A2A bridge with the caller's key."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import get_principal, require
from app.core.context import current_request_id
from app.core.errors import Forbidden
from app.core.principal import Principal
from app.data.jsonsafe import js
from app.db import models as m
from app.db.ownership import NotFound, owned_select
from app.db.session import get_db

router = APIRouter(prefix="/a2a/tasks", tags=["a2a"])


class TaskUpsert(BaseModel):
    context_id: str | None = None
    agent_name: str = Field(max_length=60)
    state: str = Field(max_length=20)
    request_message: dict[str, Any] = Field(default_factory=dict)
    artifacts: list[dict[str, Any]] = Field(default_factory=list)
    run_id: int | None = None
    error: str | None = None


def _out(t: m.A2ATask) -> dict[str, Any]:
    return {"id": t.id, "context_id": t.context_id, "agent_name": t.agent_name, "state": t.state, "run_id": t.run_id,
            "artifacts": t.artifacts, "error": t.error, "request_message": t.request_message,
            "created_at": t.created_at.isoformat(), "updated_at": t.updated_at.isoformat()}


@router.put("/{task_id}")
def upsert(task_id: str, body: TaskUpsert, p: Principal = Depends(require("agents:run")),
           db: Session = Depends(get_db)) -> dict[str, Any]:
    if p.source != "a2a":
        raise Forbidden("only the A2A bridge records A2A tasks")
    t = db.get(m.A2ATask, task_id)
    if t is not None and t.owner_id != p.owner_id:
        raise NotFound("A2ATask")
    if t is None:
        t = m.A2ATask(id=task_id[:64], owner_id=p.owner_id, api_key_id=p.api_key_id, request_id=current_request_id(),
                      agent_name=body.agent_name, state=body.state, request_message=js(body.request_message))
        db.add(t)
    t.context_id, t.state, t.artifacts, t.error = body.context_id, body.state, js(body.artifacts), body.error
    if body.run_id is not None:
        t.run_id = body.run_id
    db.commit()
    return _out(t)


@router.get("")
def list_tasks(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    rows = db.execute(owned_select(m.A2ATask, p).order_by(m.A2ATask.created_at.desc()).limit(100)).scalars()
    return [_out(t) for t in rows]
