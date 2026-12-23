"""Deterministic dataset profiling: types, quality, statistics, correlations, distributions, insights."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from app.data.jsonsafe import js

HIST_BINS = 20
TOP_VALUES = 10
STRONG_CORR = 0.7


def infer_kind(s: pd.Series) -> str:
    if pd.api.types.is_bool_dtype(s):
        return "boolean"
    if pd.api.types.is_numeric_dtype(s):
        return "numeric"
    if pd.api.types.is_datetime64_any_dtype(s):
        return "datetime"
    non_null = s.dropna().astype(str)
    if non_null.empty:
        return "empty"
    lowered = set(non_null.str.lower().unique()[:10])
    if lowered <= {"true", "false", "yes", "no", "0", "1"} and len(lowered) <= 2:
        return "boolean"
    sample = non_null.head(200)
    if sample.str.match(r"^\d{4}-\d{2}-\d{2}").mean() > 0.9:
        return "datetime"
    numeric_like = pd.to_numeric(sample.str.replace(",", "", regex=False), errors="coerce").notna().mean()
    if numeric_like > 0.95:
        return "numeric_text"
    nunique = s.nunique(dropna=True)
    if nunique <= max(50, int(0.05 * len(s))):
        return "categorical"
    avg_len = sample.str.len().mean()
    return "text" if avg_len > 30 else "categorical"


def column_profile(name: str, s: pd.Series) -> dict[str, Any]:
    n = len(s)
    missing = int(s.isna().sum())
    kind = infer_kind(s)
    info: dict[str, Any] = {
        "name": name,
        "dtype": str(s.dtype),
        "kind": kind,
        "missing": missing,
        "missing_pct": round(100 * missing / n, 3) if n else 0.0,
        "unique": int(s.nunique(dropna=True)),
        "sample": js(s.dropna().head(5).tolist()),
    }
    if kind == "numeric":
        x = s.dropna().astype(float)
        if len(x):
            q1, q3 = np.percentile(x, [25, 75])
            iqr = q3 - q1
            outliers = int(((x < q1 - 1.5 * iqr) | (x > q3 + 1.5 * iqr)).sum()) if iqr > 0 else 0
            info["stats"] = js({
                "count": len(x), "mean": x.mean(), "std": x.std(), "min": x.min(), "p25": q1,
                "median": x.median(), "p75": q3, "max": x.max(), "skew": x.skew() if len(x) > 2 else 0.0,
                "zeros": int((x == 0).sum()), "outliers_iqr": outliers,
            })
    else:
        vc = s.astype("string").value_counts(dropna=True).head(TOP_VALUES)
        info["top_values"] = [{"value": str(k), "count": int(v)} for k, v in vc.items()]
    return info


def distributions(df: pd.DataFrame, cols: list[dict[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for c in cols:
        s = df[c["name"]]
        if c["kind"] == "numeric":
            x = s.dropna().astype(float)
            if len(x) == 0:
                continue
            counts, edges = np.histogram(x, bins=min(HIST_BINS, max(1, int(x.nunique()))))
            out[c["name"]] = {"type": "histogram", "bins": [
                {"start": js(edges[i]), "end": js(edges[i + 1]), "count": int(counts[i])} for i in range(len(counts))
            ]}
        elif c["kind"] in ("categorical", "boolean"):
            out[c["name"]] = {"type": "bar", "values": c.get("top_values", [])}
    return out


def correlations(df: pd.DataFrame, cols: list[dict[str, Any]]) -> dict[str, Any]:
    numeric = [c["name"] for c in cols if c["kind"] == "numeric" and c["unique"] > 1]
    if len(numeric) < 2:
        return {"columns": numeric, "matrix": [], "method": "pearson"}
    corr = df[numeric].astype(float).corr(method="pearson")
    return {"columns": numeric, "matrix": js(corr.values), "method": "pearson"}


def insights(df: pd.DataFrame, cols: list[dict[str, Any]], dup: int, corr: dict[str, Any]) -> list[dict[str, Any]]:
    """Rule-based findings. Every number here is computed, never generated."""
    found: list[dict[str, Any]] = []
    n = len(df)
    if dup:
        found.append({"type": "duplicates", "severity": "warning",
                      "message": f"{dup} duplicate rows ({100 * dup / n:.2f}% of {n}).", "value": dup})
    for c in cols:
        if c["missing_pct"] >= 5:
            found.append({"type": "missing", "severity": "warning" if c["missing_pct"] < 40 else "critical",
                          "column": c["name"], "value": c["missing_pct"],
                          "message": f"'{c['name']}' is missing in {c['missing_pct']:.2f}% of rows."})
        st = c.get("stats")
        if st and st.get("outliers_iqr"):
            pct = 100 * st["outliers_iqr"] / max(1, st["count"])
            if pct >= 1:
                found.append({"type": "outliers", "severity": "info", "column": c["name"], "value": st["outliers_iqr"],
                              "message": f"'{c['name']}' has {st['outliers_iqr']} IQR outliers ({pct:.2f}%)."})
        if st and st.get("skew") is not None and abs(st["skew"]) >= 2:
            found.append({"type": "skew", "severity": "info", "column": c["name"], "value": st["skew"],
                          "message": f"'{c['name']}' is highly skewed (skew {st['skew']:.2f})."})
        if c["unique"] == 1:
            found.append({"type": "constant", "severity": "info", "column": c["name"],
                          "message": f"'{c['name']}' has a single value and carries no information."})
        if c["kind"] in ("categorical", "text") and c["unique"] == n and n > 20:
            found.append({"type": "identifier", "severity": "info", "column": c["name"],
                          "message": f"'{c['name']}' is unique per row and looks like an identifier."})
    names, mat = corr["columns"], corr["matrix"]
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            r = mat[i][j]
            if r is not None and abs(r) >= STRONG_CORR:
                found.append({"type": "correlation", "severity": "info", "columns": [names[i], names[j]], "value": r,
                              "message": f"'{names[i]}' and '{names[j]}' are strongly correlated (r = {r:.3f})."})
    return found


def profile_dataframe(df: pd.DataFrame) -> dict[str, Any]:
    cols = [column_profile(c, df[c]) for c in df.columns]
    dup = int(df.duplicated().sum())
    corr = correlations(df, cols)
    total_cells = df.shape[0] * df.shape[1]
    missing_cells = int(df.isna().sum().sum())
    stats = {
        "rows": int(df.shape[0]),
        "columns": int(df.shape[1]),
        "missing_cells": missing_cells,
        "missing_cells_pct": round(100 * missing_cells / total_cells, 3) if total_cells else 0.0,
        "duplicate_rows": dup,
        "memory_bytes": int(df.memory_usage(deep=True).sum()),
        "kinds": {k: sum(1 for c in cols if c["kind"] == k) for k in sorted({c["kind"] for c in cols})},
    }
    return {
        "columns": cols,
        "stats": stats,
        "correlations": corr,
        "distributions": distributions(df, cols),
        "duplicate_count": dup,
        "insights": insights(df, cols, dup, corr),
    }


def preview(df: pd.DataFrame, offset: int = 0, limit: int = 50) -> dict[str, Any]:
    page = df.iloc[offset: offset + limit]
    return {"columns": list(df.columns), "rows": js(page.astype(object).where(page.notna(), None).values.tolist()),
            "offset": offset, "limit": limit, "total": int(len(df))}
