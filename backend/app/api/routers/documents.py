from __future__ import annotations

from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, Query, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.api.deps import limit, require
from app.core.config import get_settings
from app.core.errors import ValidationFailed
from app.core.principal import Principal
from app.db import models as m
from app.db.session import get_db
from app.schemas.common import DocumentOut
from app.services import documents as svc
from app.services.audit import audit
from app.services.storage import resolve_inside

router = APIRouter(prefix="/documents", tags=["documents"])


def _chunk_params(size: int | None, overlap: int | None) -> tuple[int, int]:
    s = get_settings()
    size = size or s.chunk_size
    overlap = s.chunk_overlap if overlap is None else overlap
    if not 100 <= size <= 4000 or not 0 <= overlap < size // 2:
        raise ValidationFailed("chunk_size must be 100-4000 and chunk_overlap below half of it")
    return size, overlap


@router.post("", response_model=DocumentOut, status_code=202)
def upload(background: BackgroundTasks, file: UploadFile = File(...), chunk_size: int | None = Form(None),
           chunk_overlap: int | None = Form(None), p: Principal = Depends(require("documents:write")),
           _: None = Depends(limit("upload")), db: Session = Depends(get_db)) -> m.Document:
    size, overlap = _chunk_params(chunk_size, chunk_overlap)
    doc = svc.create_from_upload(db, p, file.filename, file.file)
    background.add_task(svc.index_document, doc.id, size, overlap)
    return doc


@router.get("", response_model=list[DocumentOut])
def list_(p: Principal = Depends(require("documents:read")), db: Session = Depends(get_db)):  # type: ignore[no-untyped-def]
    return svc.list_for(db, p)


@router.get("/{document_id}", response_model=DocumentOut)
def get(document_id: int, p: Principal = Depends(require("documents:read")), db: Session = Depends(get_db)) -> m.Document:
    return svc.get(db, p, document_id)


@router.get("/{document_id}/pages")
def pages(document_id: int, page: int | None = Query(None, ge=1), p: Principal = Depends(require("documents:read")),
          db: Session = Depends(get_db)) -> dict[str, Any]:
    doc = svc.get(db, p, document_id)
    return {"document_id": doc.id, "filename": doc.filename, "page_count": doc.page_count, "page": page,
            "chunks": svc.page_text(db, doc, page)}


@router.get("/{document_id}/file")
def original(document_id: int, p: Principal = Depends(require("documents:read")), db: Session = Depends(get_db)) -> FileResponse:
    doc = svc.get(db, p, document_id)
    return FileResponse(resolve_inside(doc.file_path), media_type=doc.mime_type, filename=doc.filename,
                        content_disposition_type="inline" if doc.file_type == "pdf" else "attachment",
                        headers={"X-Content-Type-Options": "nosniff", "Content-Security-Policy": "sandbox"})


@router.post("/{document_id}/reindex", response_model=DocumentOut, status_code=202)
def reindex(document_id: int, background: BackgroundTasks, chunk_size: int | None = None,
            chunk_overlap: int | None = None, p: Principal = Depends(require("documents:write")),
            db: Session = Depends(get_db)) -> m.Document:
    size, overlap = _chunk_params(chunk_size, chunk_overlap)
    doc = svc.get(db, p, document_id)
    svc.start_reindex(db, doc)
    background.add_task(svc.index_document, doc.id, size, overlap)
    return doc


@router.delete("/{document_id}", status_code=204)
def delete(document_id: int, p: Principal = Depends(require("documents:write")), db: Session = Depends(get_db)) -> None:
    doc = svc.get(db, p, document_id, admin_override=True)
    owner = doc.owner_id
    complete = svc.delete_document(db, doc)
    audit("document.deleted", p, target_type="document", target_id=document_id, target_owner_id=owner,
          details={"cross_user_admin": owner != p.owner_id, "complete": complete})
