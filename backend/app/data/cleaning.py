"""Cleaning operations. Each returns a new DataFrame; the caller stores it as a new dataset version."""

from __future__ import annotations

from typing import Annotated, Any, Literal

import pandas as pd
from pydantic import BaseModel, Field

from app.core.errors import ValidationFailed


class DropDuplicates(BaseModel):
    operation: Literal["drop_duplicates"] = "drop_duplicates"
    subset: list[str] | None = None
    keep: Literal["first", "last"] = "first"


class Impute(BaseModel):
    operation: Literal["impute"] = "impute"
    columns: list[str] = Field(min_length=1)
    strategy: Literal["mean", "median", "mode", "constant", "drop_rows"]
    value: str | float | int | None = None


class DropColumns(BaseModel):
    operation: Literal["drop_columns"] = "drop_columns"
    columns: list[str] = Field(min_length=1)


class ConvertType(BaseModel):
    operation: Literal["convert_type"] = "convert_type"
    column: str
    to: Literal["integer", "float", "string", "datetime", "category", "boolean"]


CleaningOp = Annotated[DropDuplicates | Impute | DropColumns | ConvertType, Field(discriminator="operation")]


def _check(df: pd.DataFrame, cols: list[str]) -> None:
    missing = [c for c in cols if c not in df.columns]
    if missing:
        raise ValidationFailed(f"unknown columns: {', '.join(missing)}", code="unknown_column")


def apply(df: pd.DataFrame, op: DropDuplicates | Impute | DropColumns | ConvertType) -> tuple[pd.DataFrame, dict[str, Any]]:
    out = df.copy()
    if isinstance(op, DropDuplicates):
        if op.subset:
            _check(df, op.subset)
        out = out.drop_duplicates(subset=op.subset, keep=op.keep).reset_index(drop=True)
        return out, {"removed_rows": len(df) - len(out)}
    if isinstance(op, Impute):
        _check(df, op.columns)
        filled: dict[str, Any] = {}
        if op.strategy == "drop_rows":
            out = out.dropna(subset=op.columns).reset_index(drop=True)
            return out, {"removed_rows": len(df) - len(out)}
        for c in op.columns:
            s = out[c]
            if op.strategy in ("mean", "median"):
                if not pd.api.types.is_numeric_dtype(s):
                    raise ValidationFailed(f"'{c}' is not numeric; use mode or constant", code="not_numeric")
                v = s.mean() if op.strategy == "mean" else s.median()
            elif op.strategy == "mode":
                modes = s.mode(dropna=True)
                if modes.empty:
                    raise ValidationFailed(f"'{c}' has no values to compute a mode")
                v = modes.iloc[0]
            else:
                if op.value is None:
                    raise ValidationFailed("constant imputation needs a value")
                v = op.value
            count = int(s.isna().sum())
            out[c] = s.fillna(v)
            filled[c] = {"filled": count, "value": v if isinstance(v, (str, int)) else float(v)}
        return out, {"filled": filled}
    if isinstance(op, DropColumns):
        _check(df, op.columns)
        if len(op.columns) >= df.shape[1]:
            raise ValidationFailed("cannot drop every column")
        return out.drop(columns=op.columns), {"dropped": op.columns}
    _check(df, [op.column])
    s = out[op.column]
    before_missing = int(s.isna().sum())
    if op.to in ("integer", "float"):
        conv = pd.to_numeric(s.astype("string").str.replace(",", "", regex=False), errors="coerce") \
            if not pd.api.types.is_numeric_dtype(s) else s.astype(float)
        out[op.column] = conv.round().astype("Int64") if op.to == "integer" else conv.astype(float)
    elif op.to == "string":
        out[op.column] = s.astype("string")
    elif op.to == "datetime":
        out[op.column] = pd.to_datetime(s, errors="coerce")
    elif op.to == "category":
        out[op.column] = s.astype("category")
    else:
        mapping = {"true": True, "yes": True, "1": True, "false": False, "no": False, "0": False}
        out[op.column] = s.astype("string").str.strip().str.lower().map(mapping).astype("boolean")
    coerced = int(out[op.column].isna().sum()) - before_missing
    return out, {"coerced_to_missing": max(0, coerced)}
