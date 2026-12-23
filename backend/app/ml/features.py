"""Feature schemas and preprocessing pipelines shared by every algorithm."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from app.core.errors import ValidationFailed
from app.data.jsonsafe import js

MAX_CATEGORIES = 200


def split_kinds(df: pd.DataFrame, features: list[str]) -> tuple[list[str], list[str]]:
    num, cat = [], []
    for f in features:
        s = df[f]
        if pd.api.types.is_bool_dtype(s):
            cat.append(f)
        elif pd.api.types.is_numeric_dtype(s):
            num.append(f)
        else:
            if s.nunique(dropna=True) > MAX_CATEGORIES:
                raise ValidationFailed(f"'{f}' has more than {MAX_CATEGORIES} categories; drop it or convert it",
                                       code="high_cardinality")
            cat.append(f)
    return num, cat


def prepare_frame(df: pd.DataFrame, num: list[str], cat: list[str]) -> pd.DataFrame:
    out = df[num + cat].copy()
    for c in cat:
        out[c] = out[c].astype("string").astype(object).where(out[c].notna(), np.nan)
    for c in num:
        out[c] = pd.to_numeric(out[c], errors="coerce").astype(float)
    return out


def build_preprocessor(num: list[str], cat: list[str]) -> ColumnTransformer:
    transformers: list[tuple[str, Any, list[str]]] = []
    if num:
        transformers.append(("num", Pipeline([("impute", SimpleImputer(strategy="median")),
                                              ("scale", StandardScaler())]), num))
    if cat:
        transformers.append(("cat", Pipeline([("impute", SimpleImputer(strategy="most_frequent")),
                                              ("onehot", OneHotEncoder(handle_unknown="ignore",
                                                                       sparse_output=False))]), cat))
    return ColumnTransformer(transformers, remainder="drop", verbose_feature_names_out=False)


def feature_schema(df: pd.DataFrame, num: list[str], cat: list[str], target: str | None,
                   y: pd.Series | None) -> dict[str, Any]:
    feats: list[dict[str, Any]] = []
    for f in num:
        x = pd.to_numeric(df[f], errors="coerce")
        feats.append({"name": f, "kind": "numeric", "dtype": str(df[f].dtype),
                      "min": js(x.min()), "max": js(x.max()), "mean": js(x.mean()), "median": js(x.median())})
    for f in cat:
        vc = df[f].astype("string").value_counts()
        feats.append({"name": f, "kind": "categorical", "dtype": str(df[f].dtype),
                      "categories": [str(v) for v in vc.index[:MAX_CATEGORIES]], "most_frequent": str(vc.index[0])})
    schema: dict[str, Any] = {"features": feats, "order": num + cat, "target": target}
    if y is not None and target:
        if pd.api.types.is_numeric_dtype(y) and y.nunique() > 20:
            schema["target_kind"] = "numeric"
            schema["target_stats"] = js({"min": y.min(), "max": y.max(), "mean": y.mean()})
        else:
            schema["target_kind"] = "categorical"
            schema["target_classes"] = sorted(str(v) for v in y.dropna().unique())
    return schema


def validate_rows(schema: dict[str, Any], rows: list[dict[str, Any]]) -> tuple[pd.DataFrame, list[str]]:
    """Validate prediction input against the training feature schema."""
    if not rows:
        raise ValidationFailed("at least one row is required")
    if len(rows) > 1000:
        raise ValidationFailed("at most 1000 rows per request")
    warnings: list[str] = []
    feats = {f["name"]: f for f in schema["features"]}
    records = []
    for i, row in enumerate(rows):
        unknown = set(row) - set(feats)
        if unknown:
            warnings.append(f"row {i}: ignored unknown fields {sorted(unknown)[:5]}")
        missing = [f for f in feats if f not in row]
        if missing:
            raise ValidationFailed(f"row {i}: missing features {missing[:8]}", code="missing_features")
        rec: dict[str, Any] = {}
        for name, f in feats.items():
            v = row[name]
            if f["kind"] == "numeric":
                if v is None or v == "":
                    rec[name] = np.nan
                    continue
                try:
                    fv = float(v)
                except (TypeError, ValueError):
                    raise ValidationFailed(f"row {i}: '{name}' must be numeric", code="invalid_feature") from None
                if f.get("min") is not None and (fv < f["min"] or fv > f["max"]):
                    warnings.append(f"row {i}: '{name}'={fv} is outside the training range [{f['min']}, {f['max']}]")
                rec[name] = fv
            else:
                sv = None if v is None else str(v)
                if sv is not None and sv not in f.get("categories", []):
                    warnings.append(f"row {i}: '{name}'='{sv}' was not seen in training")
                rec[name] = sv if sv is not None else np.nan
        records.append(rec)
    return pd.DataFrame(records, columns=schema["order"]), warnings
