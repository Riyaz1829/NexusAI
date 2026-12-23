"""Tool discovery and invocation. The MCP server and A2A bridge are thin adapters over these endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.agents.tools import TOOLS, ToolContext, invoke
from app.api.deps import get_principal
from app.core.errors import Forbidden, ValidationFailed
from app.core.principal import Principal
from app.db.session import get_db

router = APIRouter(prefix="/tools", tags=["tools"])


@router.get("")
def list_tools(mcp_only: bool = False, p: Principal = Depends(get_principal)) -> list[dict[str, Any]]:
    return [{**t.schema(), "allowed": p.has(t.scope), "mcp": t.mcp} for t in TOOLS.values() if (t.mcp or not mcp_only)]


@router.post("/{name}/invoke")
def invoke_tool(name: str, args: dict[str, Any], p: Principal = Depends(get_principal),
                db: Session = Depends(get_db)) -> dict[str, Any]:
    tool = TOOLS.get(name)
    if tool is None:
        raise ValidationFailed(f"unknown tool '{name}'", code="unknown_tool")
    if tool.consequential:
        raise Forbidden("consequential tools run only inside an agent run, after human approval",
                        code="approval_required")
    if p.api_key_id and p.source == "mcp" and not tool.mcp:
        raise Forbidden("tool is not exposed over MCP", code="not_exposed")
    return {"tool": name, "result": invoke(ToolContext(db=db, principal=p, source=p.source), name, args)}
