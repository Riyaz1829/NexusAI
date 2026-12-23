"""ML workflows: training jobs, registry, verified loading and prediction (docs §7.4)."""

from __future__ import annotations

import threading
import uuid
from functools import lru_cache
from pathlib import Path
from typing import Any

import joblib
import numpy as np
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.context import current_request_id
from app.core.errors import Conflict, ValidationFailed
from app.core.logging import get_logger
from app.core.principal import Principal
from app.data.jsonsafe import js
from app.db import models as m
from app.db.ownership import get_owned, owned_select
from app.db.session import SessionLocal
from app.ml import features as F
from app.ml import training as T
from app.ml.torch_mlp import TorchTabularModel
from app.services import datasets as dsvc

log = get_logger("nexus.ml")


class TrainRequest(BaseModel):
    dataset_id: int
    task: str = Field(pattern="^(classification|regression|clustering)$")
    target: str | None = None
    features: list[str] | None = None
    algorithms: list[str] = Field(min_length=1, max_length=5)
    hyperparameters: dict[str, dict[str, Any]] = Field(default_factory=dict)
    test_size: float = Field(default=0.2, ge=0.1, le=0.4)
    seed: int = Field(default=42, ge=0, le=2**31 - 1)
    name: str | None = Field(default=None, max_length=80, pattern=r"^[A-Za-z0-9 _\-.]+$")
    positive_label: str | None = None


def start_training(db: Session, p: Principal, req: TrainRequest, *, run_inline: bool = False) -> list[m.MLModel]:
    ds = dsvc.get(db, p, req.dataset_id)  # ownership check of the cross-parent link
    df_cols = [c["name"] for c in dsvc.latest_profile(db, ds).columns]
    if req.task != "clustering":
        if not req.target or req.target not in df_cols:
            raise ValidationFailed("a valid target column is required", code="unknown_column")
    for f in req.features or []:
        if f not in df_cols:
            raise ValidationFailed(f"unknown feature '{f}'", code="unknown_column")
    hps = {a: T.merge_hyperparameters(req.task, a, req.hyperparameters.get(a)) for a in req.algorithms}
    base = (req.name or f"{ds.name}-{req.task}").strip()
    group = uuid.uuid4().hex[:12]
    deps, code = T.dependency_versions(), T.code_version()
    rows = []
    for algo in req.algorithms:
        name = f"{base}-{algo}"[:120]
        ver = (db.execute(select(func.max(m.MLModel.version)).where(m.MLModel.owner_id == p.owner_id,
                                                                  m.MLModel.name == name)).scalar() or 0) + 1
        row = m.MLModel(owner_id=p.owner_id, name=name, version=ver, task_type=req.task, algorithm=algo,
                        framework=T.ALGORITHMS[req.task][algo]["framework"], status="training",
                        dataset_id=ds.id, dataset_version=ds.version, dataset_sha256=ds.content_sha256,
                        target_column=req.target if req.task != "clustering" else None,
                        random_seed=req.seed, hyperparameters=js(hps[algo]), dependency_versions=deps,
                        code_version=code, training_group=group,
                        split_config={"test_size": req.test_size, "positive_label": req.positive_label,
                                      "features": req.features})
        db.add(row)
        rows.append(row)
    db.commit()
    ids = [r.id for r in rows]
    if run_inline:
        _train_job(ids, req)
    else:
        threading.Thread(target=_train_job, args=(ids, req), daemon=True, name=f"train-{group}").start()
    return rows


def _train_job(model_ids: list[int], req: TrainRequest) -> None:
    with SessionLocal() as db:
        for mid in model_ids:
            row = db.get(m.MLModel, mid)
            if row is None:
                continue
            ds = db.get(m.Dataset, row.dataset_id) if row.dataset_id else None
            try:
                if ds is None or ds.content_sha256 != row.dataset_sha256:
                    raise ValidationFailed("dataset version changed or was deleted before training")
                df = dsvc.dataframe(ds)
                folder = get_settings().path("models", str(row.owner_id), f"{row.id}-{uuid.uuid4().hex[:8]}")
                if row.task_type == "clustering":
                    out = T.train_kmeans(df, req.features, row.hyperparameters, row.random_seed, folder)
                else:
                    out = T.train_supervised(df, row.task_type, row.algorithm, row.target_column or "", req.features,
                                             row.hyperparameters, row.random_seed, req.test_size, folder,
                                             req.positive_label)
                checksum, size = T.artifact_checksum(T.artifact_files(folder))
                row.feature_schema, row.preprocessing = out.feature_schema, out.preprocessing
                row.split_config = {**row.split_config, **out.split_info}
                row.artifact_path, row.artifact_sha256, row.artifact_size = str(folder), checksum, size
                headline = ("f1" if row.task_type == "classification" else
                            "r2" if row.task_type == "regression" else "silhouette")
                row.metrics_summary = {"headline_metric": headline, "value": out.metrics.get(headline),
                                       **{k: out.metrics.get(k) for k in ("accuracy", "roc_auc", "rmse", "mae", "k")
                                          if k in out.metrics}}
                db.add(m.ModelEvaluation(model_id=row.id, metrics=out.metrics, confusion_matrix=out.confusion,
                                         split_info=out.split_info, details=js(out.details)))
                row.status = "ready"
                db.commit()
                log.info("model trained", extra={"data": {"model_id": row.id, "metrics": row.metrics_summary}})
            except Exception as exc:
                db.rollback()
                row = db.get(m.MLModel, mid)
                if row:
                    row.status = "failed"
                    row.error = getattr(exc, "message", None) or f"{exc.__class__.__name__}: {str(exc)[:300]}"
                    db.commit()
                log.warning("training failed", extra={"data": {"model_id": mid, "error": str(exc)[:300]}})


def get(db: Session, p: Principal, model_id: int, *, admin_override: bool = False) -> m.MLModel:
    return get_owned(db, m.MLModel, model_id, p, admin_override=admin_override)


def list_for(db: Session, p: Principal, status: str | None = None) -> list[m.MLModel]:
    q = owned_select(m.MLModel, p).order_by(m.MLModel.created_at.desc())
    if status:
        q = q.where(m.MLModel.status == status)
    return list(db.execute(q).scalars())


def evaluation(db: Session, model: m.MLModel) -> m.ModelEvaluation | None:
    return db.execute(select(m.ModelEvaluation).where(m.ModelEvaluation.model_id == model.id)
                      .order_by(m.ModelEvaluation.id.desc())).scalars().first()


class ArtifactCorrupted(Exception):
    pass


@lru_cache(maxsize=8)
def _load_cached(path: str, checksum: str, framework: str) -> Any:
    folder = Path(path)
    actual, _ = T.artifact_checksum(T.artifact_files(folder))
    if actual != checksum:
        raise ArtifactCorrupted("artifact checksum mismatch")
    if framework == "pytorch":
        return TorchTabularModel.load(folder)
    return joblib.load(folder / "pipeline.joblib")  # only server-produced artifacts are ever loaded


def load_model(db: Session, model: m.MLModel) -> tuple[Any, list[str]]:
    if model.status != "ready" or not model.artifact_path or not model.artifact_sha256:
        raise Conflict(f"model is {model.status}")
    warnings = []
    deps = T.dependency_versions()
    for pkg, v in (model.dependency_versions or {}).items():
        cur = deps.get(pkg)
        if cur and v and cur.split(".")[:2] != v.split(".")[:2]:
            warnings.append(f"{pkg} {v} at training time, {cur} now")
    # verification happens on every (re)load; the cache key includes the expected checksum
    try:
        actual, _ = T.artifact_checksum(T.artifact_files(Path(model.artifact_path)))
        if actual != model.artifact_sha256:
            raise ArtifactCorrupted("artifact checksum mismatch")
        return _load_cached(model.artifact_path, model.artifact_sha256, model.framework), warnings
    except (ArtifactCorrupted, FileNotFoundError) as exc:
        model.status = "corrupted"
        model.error = f"refused to load: {exc}"
        db.commit()
        raise Conflict("model artifact failed verification and was marked corrupted", code="artifact_corrupted") from exc


def predict(db: Session, p: Principal, model: m.MLModel, rows: list[dict[str, Any]]) -> dict[str, Any]:
    estimator, warnings = load_model(db, model)
    X, row_warnings = F.validate_rows(model.feature_schema, rows)
    warnings += row_warnings
    results: list[dict[str, Any]] = []
    if model.task_type == "classification":
        labels = estimator.predict(X)
        proba = estimator.predict_proba(X) if hasattr(estimator, "predict_proba") else None
        classes = [str(c) for c in (estimator.classes_ if hasattr(estimator, "classes_") else [])]
        for i, lab in enumerate(labels):
            item: dict[str, Any] = {"prediction": str(lab)}
            if proba is not None and classes:
                item["probabilities"] = {c: round(float(proba[i][j]), 5) for j, c in enumerate(classes)}
            results.append(item)
    elif model.task_type == "regression":
        results = [{"prediction": round(float(v), 6)} for v in np.asarray(estimator.predict(X), dtype=float)]
    else:
        results = [{"cluster": int(c)} for c in estimator.predict(X)]
    out = {"model_id": model.id, "model": f"{model.name} v{model.version}", "task": model.task_type,
           "results": results, "warnings": warnings[:50]}
    db.add(m.Prediction(model_id=model.id, requested_by=p.user_id, api_key_id=p.api_key_id,
                        request_id=current_request_id(), input=js(rows[:100]), output=js(out)))
    db.commit()
    return out


def delete(db: Session, model: m.MLModel) -> None:
    import shutil

    path = model.artifact_path
    db.delete(model)
    db.commit()
    if path:
        shutil.rmtree(path, ignore_errors=True)
