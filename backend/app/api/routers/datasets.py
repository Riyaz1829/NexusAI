from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from fastapi.responses import Response
from pydantic import TypeAdapter
from sqlalchemy.orm import Session

from app.api.deps import limit, require
from app.core.principal import Principal
from app.data import profiling
from app.data.cleaning import CleaningOp
from app.db import models as m
from app.db.ownership import get_owned
from app.db.session import get_db
from app.schemas.common import DatasetOut
from app.services import datasets as svc
from app.services.audit import audit

router = APIRouter(prefix="/datasets", tags=["datasets"])
OP = TypeAdapter(CleaningOp)


@router.post("", response_model=DatasetOut, status_code=201)
def upload(file: UploadFile = File(...), name: str | None = Form(None, max_length=200),
           p: Principal = Depends(require("datasets:write")), _: None = Depends(limit("upload")),
           db: Session = Depends(get_db)) -> m.Dataset:
    return svc.create_from_upload(db, p, file.filename, file.file, name)


@router.get("", response_model=list[DatasetOut])
def list_(latest_only: bool = False, p: Principal = Depends(require("datasets:read")),
          db: Session = Depends(get_db)):  # type: ignore[no-untyped-def]
    return svc.list_for(db, p, latest_only)


@router.get("/{dataset_id}", response_model=DatasetOut)
def get(dataset_id: int, p: Principal = Depends(require("datasets:read")), db: Session = Depends(get_db)) -> m.Dataset:
    return svc.get(db, p, dataset_id)


@router.get("/{dataset_id}/preview")
def preview(dataset_id: int, offset: int = Query(0, ge=0), limit_: int = Query(50, ge=1, le=500, alias="limit"),
            p: Principal = Depends(require("datasets:read")), db: Session = Depends(get_db)) -> dict[str, Any]:
    return profiling.preview(svc.dataframe(svc.get(db, p, dataset_id)), offset, limit_)


@router.get("/{dataset_id}/profile")
def profile(dataset_id: int, p: Principal = Depends(require("datasets:read")), db: Session = Depends(get_db)) -> dict[str, Any]:
    prof = svc.latest_profile(db, svc.get(db, p, dataset_id))
    return {"dataset_id": dataset_id, "columns": prof.columns, "stats": prof.stats, "correlations": prof.correlations,
            "distributions": prof.distributions, "insights": prof.insights, "duplicate_count": prof.duplicate_count,
            "summary": prof.llm_summary, "summary_meta": prof.llm_summary_meta, "created_at": prof.created_at.isoformat()}


@router.post("/{dataset_id}/summary")
def summary(dataset_id: int, p: Principal = Depends(require("datasets:write")), _: None = Depends(limit("llm")),
            db: Session = Depends(get_db)) -> dict[str, Any]:
    prof = svc.generate_summary(db, svc.get(db, p, dataset_id))
    return {"summary": prof.llm_summary, "meta": prof.llm_summary_meta}


@router.post("/{dataset_id}/clean", status_code=201)
def clean(dataset_id: int, body: dict[str, Any], p: Principal = Depends(require("datasets:write")),
          db: Session = Depends(get_db)) -> dict[str, Any]:
    from pydantic import ValidationError

    from app.core.errors import ValidationFailed

    try:
        op = OP.validate_python(body)
    except ValidationError as exc:
        raise ValidationFailed(f"invalid cleaning operation: {exc.errors(include_url=False)[:2]}") from None
    new, rec = svc.apply_cleaning(db, p, svc.get(db, p, dataset_id), op)
    return {"dataset": DatasetOut.model_validate(new).model_dump(mode="json"),
            "operation": {"name": rec.operation, "params": rec.params, "rows_before": rec.rows_before,
                          "rows_after": rec.rows_after}}


@router.get("/{dataset_id}/versions")
def versions(dataset_id: int, p: Principal = Depends(require("datasets:read")),
             db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    return svc.versions(db, p, svc.get(db, p, dataset_id))


@router.get("/{dataset_id}/download")
def download(dataset_id: int, format: str = Query("csv", pattern="^(csv|xlsx)$"),
             p: Principal = Depends(require("datasets:read")), db: Session = Depends(get_db)) -> Response:
    ds = svc.get(db, p, dataset_id)
    media = "text/csv" if format == "csv" else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    safe = "".join(ch for ch in ds.name if ch.isalnum() or ch in "-_") or "dataset"
    return Response(svc.export_bytes(ds, format), media_type=media, headers={
        "Content-Disposition": f'attachment; filename="{safe}-v{ds.version}.{format}"'})


@router.delete("/{dataset_id}", status_code=204)
def delete(dataset_id: int, p: Principal = Depends(require("datasets:write")), db: Session = Depends(get_db)) -> None:
    ds = get_owned(db, m.Dataset, dataset_id, p, admin_override=True)
    cross = ds.owner_id != p.owner_id
    svc.delete(db, ds)
    audit("dataset.deleted", p, target_type="dataset", target_id=dataset_id, target_owner_id=ds.owner_id,
          details={"cross_user_admin": cross})
