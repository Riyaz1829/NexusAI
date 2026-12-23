from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.agents.tools import ToolContext, invoke
from app.api.deps import require
from app.core.principal import Principal
from app.db.session import get_db
from app.schemas.common import ReportIn, ReportOut
from app.services import reports as svc
from app.services.audit import audit
from app.services.storage import resolve_inside

router = APIRouter(prefix="/reports", tags=["reports"])


@router.post("", status_code=201)
def create(body: ReportIn, p: Principal = Depends(require("reports:write")), db: Session = Depends(get_db)) -> dict[str, Any]:
    return invoke(ToolContext(db=db, principal=p, source="api"), "generate_report", body.model_dump(exclude_none=True))


@router.get("", response_model=list[ReportOut])
def list_(p: Principal = Depends(require("reports:read")), db: Session = Depends(get_db)):  # type: ignore[no-untyped-def]
    return svc.list_for(db, p)


@router.get("/{report_id}")
def get(report_id: int, p: Principal = Depends(require("reports:read")), db: Session = Depends(get_db)) -> dict[str, Any]:
    r = svc.get(db, p, report_id)
    return {**ReportOut.model_validate(r).model_dump(mode="json"),
            "markdown": resolve_inside(r.markdown_path).read_text(encoding="utf-8")}


@router.get("/{report_id}/download")
def download(report_id: int, format: str = Query("pdf", pattern="^(pdf|md)$"),
             p: Principal = Depends(require("reports:read")), db: Session = Depends(get_db)) -> FileResponse:
    r = svc.get(db, p, report_id)
    path = r.pdf_path if format == "pdf" else r.markdown_path
    assert path
    safe = "".join(ch for ch in r.title if ch.isalnum() or ch in " -_")[:60].strip().replace(" ", "-") or "report"
    return FileResponse(resolve_inside(path), media_type="application/pdf" if format == "pdf" else "text/markdown",
                        filename=f"{safe}.{format}")


@router.delete("/{report_id}", status_code=204)
def delete(report_id: int, p: Principal = Depends(require("reports:write")), db: Session = Depends(get_db)) -> None:
    r = svc.get(db, p, report_id, admin_override=True)
    owner = r.owner_id
    for path in (r.markdown_path, r.pdf_path):
        if path:
            resolve_inside(path).unlink(missing_ok=True)
    db.delete(r)
    db.commit()
    audit("report.deleted", p, target_type="report", target_id=report_id, target_owner_id=owner,
          details={"cross_user_admin": owner != p.owner_id})


