from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import require
from app.core.principal import Principal
from app.db import models as m
from app.db.session import get_db
from app.ml.training import ALGORITHMS
from app.schemas.common import ModelDetail, ModelOut, PredictIn
from app.services import ml as svc
from app.services.audit import audit

router = APIRouter(prefix="/ml", tags=["ml"])


@router.get("/algorithms")
def algorithms(p: Principal = Depends(require("ml:read"))) -> dict[str, Any]:
    return {task: {k: {"label": v["label"], "framework": v["framework"], "defaults": v["defaults"]}
                   for k, v in algos.items()} for task, algos in ALGORITHMS.items()}


@router.post("/train", response_model=list[ModelOut], status_code=202)
def train(body: svc.TrainRequest, p: Principal = Depends(require("ml:train")), db: Session = Depends(get_db)):  # type: ignore[no-untyped-def]
    rows = svc.start_training(db, p, body)
    audit("ml.training_started", p, target_type="dataset", target_id=body.dataset_id,
          details={"algorithms": body.algorithms, "task": body.task})
    return rows


@router.get("/models", response_model=list[ModelOut])
def models(status: str | None = None, p: Principal = Depends(require("ml:read")), db: Session = Depends(get_db)):  # type: ignore[no-untyped-def]
    return svc.list_for(db, p, status)


@router.get("/models/{model_id}", response_model=ModelDetail)
def model(model_id: int, p: Principal = Depends(require("ml:read")), db: Session = Depends(get_db)) -> m.MLModel:
    return svc.get(db, p, model_id)


@router.get("/models/{model_id}/evaluation")
def evaluation(model_id: int, p: Principal = Depends(require("ml:read")), db: Session = Depends(get_db)) -> dict[str, Any]:
    ev = svc.evaluation(db, svc.get(db, p, model_id))
    if ev is None:
        return {"model_id": model_id, "available": False}
    return {"model_id": model_id, "available": True, "metrics": ev.metrics, "confusion_matrix": ev.confusion_matrix,
            "split_info": ev.split_info, "details": ev.details, "created_at": ev.created_at.isoformat()}


@router.post("/models/{model_id}/predict")
def predict(model_id: int, body: PredictIn, p: Principal = Depends(require("ml:predict")),
            db: Session = Depends(get_db)) -> dict[str, Any]:
    return svc.predict(db, p, svc.get(db, p, model_id), body.rows)


@router.delete("/models/{model_id}", status_code=204)
def delete(model_id: int, p: Principal = Depends(require("ml:train")), db: Session = Depends(get_db)) -> None:
    mo = svc.get(db, p, model_id, admin_override=True)
    owner = mo.owner_id
    svc.delete(db, mo)
    audit("ml.model_deleted", p, target_type="model", target_id=model_id, target_owner_id=owner,
          details={"cross_user_admin": owner != p.owner_id})
