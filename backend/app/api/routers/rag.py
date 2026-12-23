from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import limit, require
from app.core.context import current_request_id
from app.core.principal import Principal
from app.db import models as m
from app.db.ownership import get_owned, owned_select
from app.db.session import get_db
from app.rag import answer as rag
from app.rag.calibration import active_threshold
from app.schemas.common import AskIn, SearchIn

router = APIRouter(tags=["rag"])


@router.post("/rag/search")
def search(body: SearchIn, p: Principal = Depends(require("rag:query")), db: Session = Depends(get_db)) -> dict[str, Any]:
    r = rag.retrieve(db, p, body.query, k=body.top_k, document_ids=body.document_ids)
    return {"evidence": [e.public() for e in r.evidence], "dropped_hits": r.dropped, "threshold": active_threshold()}


@router.post("/rag/ask")
def ask(body: AskIn, p: Principal = Depends(require("rag:query")), _: None = Depends(limit("llm")),
        db: Session = Depends(get_db)) -> dict[str, Any]:
    if body.session_id:
        session = get_owned(db, m.ChatSession, body.session_id, p)
    else:
        session = m.ChatSession(owner_id=p.owner_id, title=body.question[:120], document_ids=body.document_ids)
        db.add(session)
        db.commit()
    db.add(m.ChatMessage(session_id=session.id, role="user", content=body.question, request_id=current_request_id()))
    db.commit()
    result = rag.answer(db, p, body.question, document_ids=body.document_ids or session.document_ids)
    msg = m.ChatMessage(session_id=session.id, role="assistant", content=result["answer"],
                        citations=result["citations"], request_id=current_request_id(),
                        meta={k: result.get(k) for k in ("status", "mode", "provider", "confidence", "verification",
                                                         "warnings", "threshold", "best_distance", "reason",
                                                         "dropped_hits")} | {"evidence": result["evidence"]})
    db.add(msg)
    db.commit()
    return {"session_id": session.id, "message_id": msg.id, **result}


@router.get("/chat/sessions")
def sessions(p: Principal = Depends(require("documents:read")), db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    rows = db.execute(owned_select(m.ChatSession, p).order_by(m.ChatSession.created_at.desc()).limit(100)).scalars()
    return [{"id": s.id, "title": s.title, "document_ids": s.document_ids, "created_at": s.created_at.isoformat()}
            for s in rows]


@router.get("/chat/sessions/{session_id}/messages")
def messages(session_id: int, p: Principal = Depends(require("documents:read")),
             db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    s = get_owned(db, m.ChatSession, session_id, p)
    rows = db.execute(select(m.ChatMessage).where(m.ChatMessage.session_id == s.id).order_by(m.ChatMessage.id)).scalars()
    return [{"id": x.id, "role": x.role, "content": x.content, "citations": x.citations, "meta": x.meta,
             "created_at": x.created_at.isoformat()} for x in rows]


@router.delete("/chat/sessions/{session_id}", status_code=204)
def delete_session(session_id: int, p: Principal = Depends(require("rag:query")), db: Session = Depends(get_db)) -> None:
    s = get_owned(db, m.ChatSession, session_id, p)
    db.delete(s)
    db.commit()
