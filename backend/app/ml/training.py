"""Training, evaluation and artifact persistence for classification, regression and clustering."""

from __future__ import annotations

import hashlib
import platform
import subprocess
from dataclasses import dataclass, field
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.ensemble import (
    HistGradientBoostingClassifier,
    HistGradientBoostingRegressor,
    RandomForestClassifier,
    RandomForestRegressor,
)
from sklearn.linear_model import LinearRegression, LogisticRegression, Ridge
from sklearn.metrics import (
    accuracy_score,
    balanced_accuracy_score,
    confusion_matrix,
    davies_bouldin_score,
    f1_score,
    mean_absolute_error,
    mean_squared_error,
    precision_score,
    r2_score,
    recall_score,
    roc_auc_score,
    silhouette_score,
)
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import FunctionTransformer

from app.core.errors import ValidationFailed
from app.core.security import sha256_file
from app.data.jsonsafe import js
from app.ml import features as F
from app.ml.torch_mlp import MLPConfig, TorchTabularModel

MAX_ROWS = 250_000

ALGORITHMS: dict[str, dict[str, dict[str, Any]]] = {
    "classification": {
        "logistic_regression": {"label": "Logistic Regression", "framework": "sklearn",
                                "defaults": {"alpha": 1.0, "max_iter": 2000, "class_weight": None}},
        "random_forest": {"label": "Random Forest", "framework": "sklearn",
                          "defaults": {"n_estimators": 200, "max_depth": None, "min_samples_leaf": 2}},
        "gradient_boosting": {"label": "Histogram Gradient Boosting", "framework": "sklearn",
                              "defaults": {"learning_rate": 0.1, "max_iter": 200, "max_leaf_nodes": 31}},
        "torch_mlp": {"label": "PyTorch MLP", "framework": "pytorch", "defaults": {}},
    },
    "regression": {
        "linear_regression": {"label": "Linear Regression", "framework": "sklearn", "defaults": {}},
        "ridge": {"label": "Ridge Regression", "framework": "sklearn", "defaults": {"alpha": 1.0}},
        "random_forest": {"label": "Random Forest Regressor", "framework": "sklearn",
                          "defaults": {"n_estimators": 200, "max_depth": None, "min_samples_leaf": 2}},
        "gradient_boosting": {"label": "Histogram Gradient Boosting", "framework": "sklearn",
                              "defaults": {"learning_rate": 0.1, "max_iter": 200, "max_leaf_nodes": 31}},
        "torch_mlp": {"label": "PyTorch MLP", "framework": "pytorch", "defaults": {}},
    },
    "clustering": {
        "kmeans": {"label": "K-Means", "framework": "sklearn",
                   "defaults": {"k": None, "k_min": 2, "k_max": 8, "log_transform": "auto", "min_cluster_share": 0.02}},
    },
}
for _task in ("classification", "regression"):
    ALGORITHMS[_task]["torch_mlp"]["defaults"] = {k: v for k, v in MLPConfig().__dict__.items()}


def dependency_versions() -> dict[str, str]:
    out = {"python": platform.python_version()}
    for pkg in ("numpy", "pandas", "scikit-learn", "torch", "joblib"):
        try:
            out[pkg] = version(pkg)
        except PackageNotFoundError:
            out[pkg] = "missing"
    return out


def code_version() -> str | None:
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, timeout=5,
                              cwd=Path(__file__).parent).stdout.strip() or None
    except Exception:
        return None


def _estimator(task: str, algo: str, hp: dict[str, Any], seed: int) -> Any:
    if task == "classification":
        if algo == "logistic_regression":
            return LogisticRegression(alpha=hp["alpha"], max_iter=hp["max_iter"], class_weight=hp["class_weight"],
                                      random_state=seed)
        if algo == "random_forest":
            return RandomForestClassifier(n_estimators=hp["n_estimators"], max_depth=hp["max_depth"],
                                          min_samples_leaf=hp["min_samples_leaf"], n_jobs=-1, random_state=seed)
        if algo == "gradient_boosting":
            return HistGradientBoostingClassifier(learning_rate=hp["learning_rate"], max_iter=hp["max_iter"],
                                                  max_leaf_nodes=hp["max_leaf_nodes"], random_state=seed)
    if task == "regression":
        if algo == "linear_regression":
            return LinearRegression()
        if algo == "ridge":
            return Ridge(alpha=hp["alpha"], random_state=seed)
        if algo == "random_forest":
            return RandomForestRegressor(n_estimators=hp["n_estimators"], max_depth=hp["max_depth"],
                                         min_samples_leaf=hp["min_samples_leaf"], n_jobs=-1, random_state=seed)
        if algo == "gradient_boosting":
            return HistGradientBoostingRegressor(learning_rate=hp["learning_rate"], max_iter=hp["max_iter"],
                                                 max_leaf_nodes=hp["max_leaf_nodes"], random_state=seed)
    raise ValidationFailed(f"unknown algorithm '{algo}' for {task}", code="unknown_algorithm")


def merge_hyperparameters(task: str, algo: str, given: dict[str, Any] | None) -> dict[str, Any]:
    if algo not in ALGORITHMS.get(task, {}):
        raise ValidationFailed(f"unknown algorithm '{algo}' for {task}", code="unknown_algorithm")
    defaults = dict(ALGORITHMS[task][algo]["defaults"])
    for k, v in (given or {}).items():
        if k not in defaults:
            raise ValidationFailed(f"unknown hyperparameter '{k}' for {algo}", code="unknown_hyperparameter")
        defaults[k] = v
    return defaults


@dataclass
class TrainOutcome:
    metrics: dict[str, Any]
    confusion: dict[str, Any] | None
    details: dict[str, Any]
    feature_schema: dict[str, Any]
    preprocessing: dict[str, Any]
    split_info: dict[str, Any]
    files: list[Path] = field(default_factory=list)


def _importances(est: Any, names: list[str]) -> list[dict[str, Any]]:
    vals = None
    if hasattr(est, "feature_importances_"):
        vals = np.asarray(est.feature_importances_)
    elif hasattr(est, "coef_"):
        coef = np.asarray(est.coef_)
        vals = np.abs(coef).mean(axis=0) if coef.ndim > 1 else np.abs(coef)
    if vals is None or len(vals) != len(names):
        return []
    order = np.argsort(vals)[::-1][:15]
    return [{"feature": names[i], "importance": js(vals[i])} for i in order]


def _clf_metrics(y_true: np.ndarray, y_pred: np.ndarray, proba: np.ndarray | None, classes: list[Any],
                 positive: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    binary = len(classes) == 2
    avg = "binary" if binary else "macro"
    kw: dict[str, Any] = {"average": avg, "zero_division": 0}
    if binary:
        kw["pos_label"] = positive
    m = {"accuracy": accuracy_score(y_true, y_pred), "balanced_accuracy": balanced_accuracy_score(y_true, y_pred),
         "precision": precision_score(y_true, y_pred, **kw), "recall": recall_score(y_true, y_pred, **kw),
         "f1": f1_score(y_true, y_pred, **kw), "average": avg, "positive_label": str(positive) if binary else None,
         "test_rows": int(len(y_true))}
    if proba is not None:
        try:
            if binary:
                m["roc_auc"] = roc_auc_score(y_true == positive, proba[:, classes.index(positive)])
            else:
                m["roc_auc"] = roc_auc_score(y_true, proba, multi_class="ovr", labels=classes)
        except ValueError:
            pass
    cm = confusion_matrix(y_true, y_pred, labels=classes)
    return js(m), {"labels": [str(c) for c in classes], "matrix": cm.tolist()}


def _reg_metrics(y_true: np.ndarray, y_pred: np.ndarray) -> dict[str, Any]:
    rmse = float(np.sqrt(mean_squared_error(y_true, y_pred)))
    nz = y_true != 0
    mape = float(np.mean(np.abs((y_true[nz] - y_pred[nz]) / y_true[nz])) * 100) if nz.any() else None
    return js({"mae": mean_absolute_error(y_true, y_pred), "rmse": rmse, "r2": r2_score(y_true, y_pred),
               "mape_pct": mape, "test_rows": int(len(y_true))})


def train_supervised(df: pd.DataFrame, task: str, algo: str, target: str, features: list[str] | None,
                     hp: dict[str, Any], seed: int, test_size: float, out_dir: Path,
                     positive_label: str | None = None) -> TrainOutcome:
    if target not in df.columns:
        raise ValidationFailed(f"target '{target}' is not a column", code="unknown_column")
    feats = features or [c for c in df.columns if c != target]
    bad = [f for f in feats if f not in df.columns or f == target]
    if bad:
        raise ValidationFailed(f"invalid features: {bad[:5]}", code="unknown_column")
    data = df.dropna(subset=[target])
    if len(data) > MAX_ROWS:
        raise ValidationFailed(f"at most {MAX_ROWS} rows can be used for training")
    if len(data) < 30:
        raise ValidationFailed("at least 30 labelled rows are needed to train and evaluate", code="too_few_rows")
    num, cat = F.split_kinds(data, feats)
    X = F.prepare_frame(data, num, cat)
    y_raw = data[target]
    if task == "classification":
        y = y_raw.astype(str).to_numpy()
        classes = sorted(set(y.tolist()))
        if len(classes) < 2:
            raise ValidationFailed("the target needs at least two classes")
        if len(classes) > 50:
            raise ValidationFailed("too many classes for classification (max 50); use regression?")
        counts = pd.Series(y).value_counts()
        positive = positive_label if positive_label in classes else (counts.index[-1] if len(classes) == 2 else None)
        stratify = y if counts.min() >= 2 else None
    else:
        if not pd.api.types.is_numeric_dtype(y_raw):
            raise ValidationFailed("regression needs a numeric target", code="not_numeric")
        y = y_raw.astype(float).to_numpy()  # type: ignore[assignment]
        classes, positive, stratify = [], None, None
    Xtr, Xte, ytr, yte = train_test_split(X, y, test_size=test_size, random_state=seed, stratify=stratify)
    pre = F.build_preprocessor(num, cat)
    out_dir.mkdir(parents=True, exist_ok=True)
    details: dict[str, Any] = {}
    if algo == "torch_mlp":
        model = TorchTabularModel(task, pre, MLPConfig(**hp), seed).fit(Xtr, ytr)
        pred = model.predict(Xte)
        proba = model.predict_proba(Xte) if task == "classification" else None
        files = model.save(out_dir)
        details["training_history"] = model.history
        details["best_epoch"] = model.best_epoch
        details["epochs_run"] = len(model.history)
    else:
        pipe = Pipeline([("preprocess", pre), ("model", _estimator(task, algo, hp, seed))])
        pipe.fit(Xtr, ytr)
        pred = pipe.predict(Xte)
        proba = pipe.predict_proba(Xte) if task == "classification" and hasattr(pipe, "predict_proba") else None
        if proba is not None:
            order = [str(c) for c in pipe.classes_]
            proba = proba[:, [order.index(c) for c in classes]]
        joblib.dump(pipe, out_dir / "pipeline.joblib")
        files = [out_dir / "pipeline.joblib"]
        names = list(pipe.named_steps["preprocess"].get_feature_names_out())
        details["feature_importance"] = _importances(pipe.named_steps["model"], names)
    if task == "classification":
        metrics, confusion = _clf_metrics(np.asarray(yte), np.asarray(pred), proba, classes, positive)
        details["class_balance_test"] = {str(k): int(v) for k, v in pd.Series(yte).value_counts().items()}
    else:
        metrics, confusion = _reg_metrics(np.asarray(yte, dtype=float), np.asarray(pred, dtype=float)), None
        sample = np.random.default_rng(seed).choice(len(yte), size=min(300, len(yte)), replace=False)
        details["actual_vs_predicted"] = [[js(float(yte[i])), js(float(pred[i]))] for i in sample]
    schema = F.feature_schema(data, num, cat, target, y_raw)
    pre_desc = {"numeric": {"columns": num, "steps": ["median imputation", "standard scaling"]},
                "categorical": {"columns": cat, "steps": ["most-frequent imputation", "one-hot (unknown ignored)"]},
                "rows_dropped_missing_target": int(len(df) - len(data))}
    split = {"seed": seed, "test_size": test_size, "stratified": stratify is not None,
             "train_rows": int(len(Xtr)), "test_rows": int(len(Xte))}
    return TrainOutcome(metrics, confusion, details, schema, pre_desc, split, files)


SKEW_FOR_LOG = 1.0


def log1p_columns(X: pd.DataFrame, columns: list[str]) -> pd.DataFrame:
    """log(1 + x) for non-negative skewed columns; picklable so it can live inside the saved Pipeline."""
    X = X.copy()
    for c in columns:
        X[c] = np.log1p(np.clip(pd.to_numeric(X[c], errors="coerce").astype(float), 0, None))
    return X


def _skew(col: pd.Series) -> float:
    value: Any = pd.to_numeric(col, errors="coerce").skew()
    return 0.0 if pd.isna(value) else float(value)


def _log_columns(X: pd.DataFrame, num: list[str], mode: Any) -> list[str]:
    if mode in (False, "none", "off"):
        return []
    if mode in (True, "all"):
        return [c for c in num if (X[c].dropna() >= 0).all()]
    if mode != "auto":
        raise ValidationFailed("log_transform must be auto, all or none", code="invalid_hyperparameter")
    return [c for c in num if (X[c].dropna() >= 0).all() and abs(_skew(X[c])) > SKEW_FOR_LOG]


def train_kmeans(df: pd.DataFrame, features: list[str] | None, hp: dict[str, Any], seed: int,
                 out_dir: Path) -> TrainOutcome:
    feats = features or [c for c in df.columns if pd.api.types.is_numeric_dtype(df[c])]
    bad = [f for f in feats if f not in df.columns]
    if bad or not feats:
        raise ValidationFailed(f"invalid or empty feature list {bad[:5]}", code="unknown_column")
    if len(df) > MAX_ROWS:
        raise ValidationFailed(f"at most {MAX_ROWS} rows")
    num, cat = F.split_kinds(df, feats)
    X = F.prepare_frame(df, num, cat)
    logged = _log_columns(X, num, hp.get("log_transform", "auto"))
    log_step = FunctionTransformer(log1p_columns, kw_args={"columns": logged}, validate=False)
    pre = F.build_preprocessor(num, cat)
    Xt = pre.fit_transform(log_step.fit_transform(X))
    min_share = float(hp.get("min_cluster_share") or 0.0)
    if not 0 <= min_share < 0.5:
        raise ValidationFailed("min_cluster_share must be in [0, 0.5)", code="invalid_hyperparameter")
    rng = np.random.default_rng(seed)
    sample = rng.choice(len(Xt), size=min(5000, len(Xt)), replace=False)
    ks = [int(hp["k"])] if hp.get("k") else list(range(int(hp["k_min"]), int(hp["k_max"]) + 1))
    if any(k < 2 or k >= len(Xt) for k in ks):
        raise ValidationFailed("k must be at least 2 and smaller than the number of rows")
    search = []
    best = None
    fallback = None
    for k in ks:
        km = KMeans(n_clusters=k, n_init=10, random_state=seed).fit(Xt)
        sil = float(silhouette_score(Xt[sample], km.labels_[sample]))
        smallest = float(np.bincount(km.labels_).min() / len(Xt))
        eligible = smallest >= min_share
        search.append({"k": k, "silhouette": round(sil, 5), "inertia": round(float(km.inertia_), 3),
                       "smallest_cluster_share": round(smallest, 4), "eligible": eligible})
        if fallback is None or sil > fallback[1]:
            fallback = (km, sil)
        # Silhouette alone rewards splitting off a handful of outliers; require a minimum cluster share.
        if eligible and (best is None or sil > best[1]):
            best = (km, sil)
    selection = "max silhouette among k with smallest cluster >= min_cluster_share"
    if best is None:
        best, selection = fallback, "max silhouette (no k met min_cluster_share)"
    assert best is not None
    km = best[0]
    labels = km.labels_
    profiles = []
    frame = df[feats].copy()
    frame["_cluster"] = labels
    for cid, grp in frame.groupby("_cluster"):
        prof: dict[str, Any] = {"cluster": int(str(cid)), "size": int(len(grp)), "share_pct": round(100 * len(grp) / len(df), 2)}
        prof["numeric_means"] = {c: js(pd.to_numeric(grp[c], errors="coerce").mean()) for c in num}
        prof["top_categories"] = {c: str(grp[c].astype("string").mode().iloc[0]) for c in cat if not grp[c].dropna().empty}
        profiles.append(prof)
    pipe = Pipeline([("log1p", log_step), ("preprocess", pre), ("model", km)])
    out_dir.mkdir(parents=True, exist_ok=True)
    joblib.dump(pipe, out_dir / "pipeline.joblib")
    metrics = js({"silhouette": best[1], "davies_bouldin": davies_bouldin_score(Xt[sample], labels[sample]),
                  "inertia": km.inertia_, "k": int(km.n_clusters), "rows": int(len(df)),
                  "silhouette_sample_rows": int(len(sample))})
    schema = F.feature_schema(df, num, cat, None, None)
    return TrainOutcome(metrics, None, {"k_search": search, "k_selection": selection, "log1p_columns": logged,
                                        "cluster_profiles": profiles}, schema,
                        {"log1p": {"columns": logged, "rule": f"auto: non-negative and |skew| > {SKEW_FOR_LOG}"},
                         "numeric": {"columns": num, "steps": ["median imputation", "standard scaling"]},
                         "categorical": {"columns": cat, "steps": ["most-frequent imputation", "one-hot"]}},
                        {"seed": seed, "test_size": 0.0, "note": "unsupervised: fitted on all rows"},
                        [out_dir / "pipeline.joblib"])


def artifact_checksum(files: list[Path]) -> tuple[str, int]:
    """SHA-256 over the sorted (name, sha256) list of every artifact file."""
    h = hashlib.sha256()
    size = 0
    for f in sorted(files, key=lambda p: p.name):
        h.update(f"{f.name}:{sha256_file(f)}\n".encode())
        size += f.stat().st_size
    return h.hexdigest(), size


def artifact_files(folder: Path) -> list[Path]:
    return sorted(p for p in folder.iterdir() if p.is_file())
