"""Dataset workflows: upload, profile, clean into new versions, summarise, export."""

from __future__ import annotations

import uuid
from functools import lru_cache
from pathlib import Path
from typing import Any, BinaryIO

import pandas as pd
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import ValidationFailed
from app.core.principal import Principal
from app.core.security import sha256_file
from app.data import cleaning, io, profiling
from app.data.jsonsafe import js
from app.db import models as m
from app.db.ownership import get_owned, owned_select
from app.llm.gateway import LLMUnavailable, get_llm
from app.llm.grounding import unverified_numbers
from app.services.storage import resolve_inside, safe_display_name, store_stream


@lru_cache(maxsize=16)
def _load(path: str, file_type: str, sha: str) -> pd.DataFrame:  # sha makes the cache key content-addressed
    return io.read_table(Path(path), file_type)


def dataframe(ds: m.Dataset) -> pd.DataFrame:
    return _load(str(resolve_inside(ds.file_path)), ds.file_type, ds.content_sha256).copy()


def create_from_upload(db: Session, p: Principal, filename: str | None, stream: BinaryIO, name: str | None = None) -> m.Dataset:
    display = safe_display_name(filename)
    ext = Path(display).suffix.lower().lstrip(".")
    if ext not in ("csv", "xlsx"):
        raise ValidationFailed("only .csv and .xlsx files are supported", code="unsupported_type")
    stored = store_stream(stream, "datasets", p.owner_id, ext)
    try:
        ftype = io.detect_type(display, stored.head)
        df = io.read_table(stored.path, ftype)
    except Exception:
        stored.path.unlink(missing_ok=True)
        raise
    ds = m.Dataset(owner_id=p.owner_id, name=(name or Path(display).stem)[:200], original_filename=display,
                   file_path=str(stored.path), file_type=ftype, size_bytes=stored.size,
                   content_sha256=stored.sha256, row_count=int(df.shape[0]), column_count=int(df.shape[1]), version=1)
    db.add(ds)
    db.flush()
    ds.root_id = ds.id
    _profile(db, ds, df)
    db.commit()
    return ds


def _profile(db: Session, ds: m.Dataset, df: pd.DataFrame) -> m.DatasetProfile:
    prof = profiling.profile_dataframe(df)
    row = m.DatasetProfile(dataset_id=ds.id, columns=prof["columns"], stats=prof["stats"],
                           correlations=prof["correlations"], distributions=prof["distributions"],
                           insights=prof["insights"], duplicate_count=prof["duplicate_count"])
    db.add(row)
    db.flush()
    return row


def get(db: Session, p: Principal, dataset_id: int) -> m.Dataset:
    return get_owned(db, m.Dataset, dataset_id, p)


def list_for(db: Session, p: Principal, latest_only: bool = False) -> list[m.Dataset]:
    rows = list(db.execute(owned_select(m.Dataset, p).order_by(m.Dataset.created_at.desc())).scalars())
    if latest_only:
        seen: set[int] = set()
        latest = []
        for r in sorted(rows, key=lambda r: (r.root_id or r.id, -r.version)):
            if (r.root_id or r.id) not in seen:
                seen.add(r.root_id or r.id)
                latest.append(r)
        rows = sorted(latest, key=lambda r: r.created_at, reverse=True)
    return rows


def latest_profile(db: Session, ds: m.Dataset) -> m.DatasetProfile:
    prof = db.execute(select(m.DatasetProfile).where(m.DatasetProfile.dataset_id == ds.id)
                      .order_by(m.DatasetProfile.id.desc())).scalars().first()
    if prof is None:
        prof = _profile(db, ds, dataframe(ds))
        db.commit()
    return prof


def apply_cleaning(db: Session, p: Principal, ds: m.Dataset, op: Any) -> tuple[m.Dataset, m.CleaningOperation]:
    df = dataframe(ds)
    out, effect = cleaning.apply(df, op)
    if out.shape[0] == 0:
        raise ValidationFailed("this operation would remove every row")
    root = ds.root_id or ds.id
    next_version = (db.execute(select(func.max(m.Dataset.version)).where(m.Dataset.root_id == root)).scalar() or 1) + 1
    folder = get_settings().path("uploads", "datasets", str(ds.owner_id))
    path = folder / f"{uuid.uuid4().hex}.csv"
    io.write_csv(out, path)
    new = m.Dataset(owner_id=ds.owner_id, name=ds.name, original_filename=ds.original_filename, file_path=str(path),
                    file_type="csv", size_bytes=path.stat().st_size, content_sha256=sha256_file(path),
                    row_count=int(out.shape[0]), column_count=int(out.shape[1]), version=next_version,
                    root_id=root, parent_dataset_id=ds.id)
    db.add(new)
    db.flush()
    # Profile what is actually stored (CSV round trip), so profile and file always agree.
    _profile(db, new, io.read_table(path, "csv"))
    params = js(op.model_dump())
    rec = m.CleaningOperation(dataset_id=ds.id, operation=op.operation, params={**params, "effect": js(effect)},
                              result_dataset_id=new.id, rows_before=int(df.shape[0]), rows_after=int(out.shape[0]))
    db.add(rec)
    db.commit()
    return new, rec


def versions(db: Session, p: Principal, ds: m.Dataset) -> list[dict[str, Any]]:
    root = ds.root_id or ds.id
    rows = list(db.execute(owned_select(m.Dataset, p).where(m.Dataset.root_id == root)
                           .order_by(m.Dataset.version)).scalars())
    ops = {o.result_dataset_id: o for o in db.execute(
        select(m.CleaningOperation).where(m.CleaningOperation.result_dataset_id.in_([r.id for r in rows]))).scalars()}
    out = []
    for r in rows:
        op = ops.get(r.id)
        out.append({"id": r.id, "version": r.version, "rows": r.row_count, "columns": r.column_count,
                    "created_at": r.created_at.isoformat(), "parent_dataset_id": r.parent_dataset_id,
                    "sha256": r.content_sha256,
                    "operation": {"name": op.operation, "params": op.params, "rows_before": op.rows_before,
                                  "rows_after": op.rows_after} if op else None})
    return out


class SummaryOut(BaseModel):
    summary: str = Field(description="3-6 sentence plain-English summary for a business reader")
    key_points: list[str] = Field(default_factory=list, description="up to 5 short bullet points")


SUMMARY_SYSTEM = (
    "You are a data analyst. Summarise a dataset for a business reader using ONLY the JSON facts given. "
    "Every number you write must appear in the facts. Do not guess what columns mean beyond their names. "
    "Do not invent causes, trends over time or business outcomes that the facts do not show."
)


def summary_facts(ds: m.Dataset, prof: m.DatasetProfile) -> dict[str, Any]:
    cols = []
    for c in prof.columns[:40]:
        item = {k: c[k] for k in ("name", "kind", "missing_pct", "unique")}
        if c.get("stats"):
            item["stats"] = {k: c["stats"][k] for k in ("mean", "median", "min", "max") if k in c["stats"]}
        if c.get("top_values"):
            item["top_values"] = c["top_values"][:3]
        cols.append(item)
    return {"dataset": ds.name, "version": ds.version, "overview": prof.stats, "columns": cols,
            "findings": [i["message"] for i in prof.insights[:12]]}


def deterministic_summary(facts: dict[str, Any]) -> SummaryOut:
    o = facts["overview"]
    kinds = ", ".join(f"{v} {k}" for k, v in o["kinds"].items())
    text = (f"'{facts['dataset']}' (version {facts['version']}) has {o['rows']:,} rows and {o['columns']} columns "
            f"({kinds}). {o['missing_cells_pct']}% of cells are missing and there are {o['duplicate_rows']:,} duplicate rows.")
    return SummaryOut(summary=text, key_points=facts["findings"][:5])


def generate_summary(db: Session, ds: m.Dataset) -> m.DatasetProfile:
    prof = latest_profile(db, ds)
    facts = summary_facts(ds, prof)
    llm = get_llm()
    meta: dict[str, Any] = {"provider": llm.label, "mode": "llm"}
    out: SummaryOut
    if llm.enabled:
        try:
            out = llm.structured(SUMMARY_SYSTEM, f"FACTS:\n{js(facts)}", SummaryOut)
        except LLMUnavailable as exc:
            out = deterministic_summary(facts)
            meta = {"provider": "rules", "mode": "deterministic", "fallback_reason": str(exc)[:200]}
    else:
        out = deterministic_summary(facts)
        meta = {"provider": "rules", "mode": "deterministic"}
    text = out.summary + ("\n\n" + "\n".join(f"- {k}" for k in out.key_points) if out.key_points else "")
    meta["unverified_numbers"] = unverified_numbers(text, facts)
    meta["grounded"] = not meta["unverified_numbers"]
    prof.llm_summary = text
    prof.llm_summary_meta = meta
    db.commit()
    return prof


def export_bytes(ds: m.Dataset, fmt: str) -> bytes:
    if fmt not in ("csv", "xlsx"):
        raise ValidationFailed("format must be csv or xlsx")
    return io.to_bytes(dataframe(ds), fmt)


def delete(db: Session, ds: m.Dataset) -> None:
    path = resolve_inside(ds.file_path)
    db.delete(ds)
    db.commit()
    path.unlink(missing_ok=True)
