from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from app.core.errors import ValidationFailed
from app.ml import features as F
from app.ml import training as T
from app.ml.torch_mlp import MLPConfig, TorchTabularModel


def clf_df(n=240):
    rng = np.random.default_rng(3)
    x1 = rng.normal(size=n)
    cat = rng.choice(["a", "b"], size=n)
    y = np.where(x1 + (cat == "a") * 0.8 + rng.normal(scale=0.3, size=n) > 0.4, "yes", "no")
    return pd.DataFrame({"x1": x1, "x2": rng.normal(size=n), "cat": cat, "y": y})


def test_sklearn_pipeline_trains_and_is_reproducible(tmp_path: Path):
    df = clf_df()
    hp = T.merge_hyperparameters("classification", "random_forest", {"n_estimators": 30})
    a = T.train_supervised(df, "classification", "random_forest", "y", None, hp, 7, 0.25, tmp_path / "a")
    b = T.train_supervised(df, "classification", "random_forest", "y", None, hp, 7, 0.25, tmp_path / "b")
    assert a.metrics["f1"] == b.metrics["f1"]
    assert a.metrics["accuracy"] > 0.7
    assert a.confusion is not None and np.array(a.confusion["matrix"]).sum() == a.split_info["test_rows"]
    assert a.feature_schema["order"] == ["x1", "x2", "cat"]
    assert a.details["feature_importance"]


def test_unknown_hyperparameter_rejected():
    with pytest.raises(ValidationFailed):
        T.merge_hyperparameters("classification", "random_forest", {"bogus": 1})
    with pytest.raises(ValidationFailed):
        T.merge_hyperparameters("regression", "kmeans", None)


def test_torch_mlp_early_stopping_and_weights_only_roundtrip(tmp_path: Path):
    df = clf_df(400)
    num, cat = F.split_kinds(df, ["x1", "x2", "cat"])
    X = F.prepare_frame(df, num, cat)
    model = TorchTabularModel("classification", F.build_preprocessor(num, cat),
                              MLPConfig(max_epochs=80, patience=3, hidden=[16]), 11).fit(X, df["y"].to_numpy())
    assert 1 <= model.best_epoch <= len(model.history) <= 80
    files = model.save(tmp_path / "m")
    loaded = TorchTabularModel.load(tmp_path / "m")
    np.testing.assert_allclose(model.predict_proba(X), loaded.predict_proba(X), rtol=1e-6)
    assert (tmp_path / "m" / "model.pt") in files


def test_regression_and_kmeans(tmp_path: Path):
    rng = np.random.default_rng(0)
    df = pd.DataFrame({"x": rng.uniform(0, 10, 200)})
    df["y"] = 3 * df["x"] + rng.normal(0, 0.5, 200)
    r = T.train_supervised(df, "regression", "linear_regression", "y", None, {}, 1, 0.2, tmp_path / "r")
    assert r.metrics["r2"] > 0.95 and r.metrics["rmse"] < 1.0
    blobs = pd.DataFrame({"a": np.r_[rng.normal(0, .3, 60), rng.normal(5, .3, 60)],
                          "b": np.r_[rng.normal(0, .3, 60), rng.normal(5, .3, 60)]})
    k = T.train_kmeans(blobs, None, {"k": None, "k_min": 2, "k_max": 4}, 0, tmp_path / "k")
    assert k.metrics["k"] == 2 and k.metrics["silhouette"] > 0.8
    assert sum(p["size"] for p in k.details["cluster_profiles"]) == 120


def test_kmeans_does_not_select_an_outlier_split(tmp_path: Path):
    """Regression (Online Retail RFM): silhouette picked k=2 = {20 extreme customers, everyone else}."""
    import joblib

    rng = np.random.default_rng(1)
    n = 600
    seg = rng.integers(0, 3, n)
    money = np.exp(rng.normal(5 + 1.5 * seg, 0.35, n))
    freq = np.exp(rng.normal(0.5 + 0.9 * seg, 0.3, n))
    money[:6] *= 400  # a handful of whales
    df = pd.DataFrame({"monetary": money, "frequency": freq})
    k = T.train_kmeans(df, None, {"k": None, "k_min": 2, "k_max": 6, "log_transform": "auto",
                                  "min_cluster_share": 0.02}, 0, tmp_path / "k")
    sizes = [p["size"] for p in k.details["cluster_profiles"]]
    assert min(sizes) / n >= 0.02, sizes
    assert set(k.details["log1p_columns"]) == {"monetary", "frequency"}
    pipe = joblib.load(tmp_path / "k" / "pipeline.joblib")  # the log step is part of the saved pipeline
    assert len(pipe.predict(df.head(5))) == 5
    raw = T.train_kmeans(df, None, {"k": None, "k_min": 2, "k_max": 6, "log_transform": "none",
                                    "min_cluster_share": 0.0}, 0, tmp_path / "raw")
    assert min(p["size"] for p in raw.details["cluster_profiles"]) < 0.02 * n  # the failure this guards against


def test_checksum_detects_tampering(tmp_path: Path):
    f = tmp_path / "pipeline.joblib"
    f.write_bytes(b"abc")
    c1, _ = T.artifact_checksum([f])
    f.write_bytes(b"abd")
    assert T.artifact_checksum([f])[0] != c1


def test_validate_rows_against_schema():
    df = clf_df()
    num, cat = F.split_kinds(df, ["x1", "cat"])
    schema = F.feature_schema(df, num, cat, "y", df["y"])
    X, warns = F.validate_rows(schema, [{"x1": 99, "cat": "zzz"}])
    assert len(X) == 1 and any("outside" in w for w in warns) and any("not seen" in w for w in warns)
    with pytest.raises(ValidationFailed):
        F.validate_rows(schema, [{"x1": 1}])
    with pytest.raises(ValidationFailed):
        F.validate_rows(schema, [{"x1": "abc", "cat": "a"}])
