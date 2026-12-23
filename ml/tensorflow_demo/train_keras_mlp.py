"""TensorFlow/Keras demo: the same tabular MLP as NexusAI's PyTorch model, trained on UCI Bank Marketing.

This is a standalone demonstration in its own virtual environment (.venv-tf); TensorFlow is NOT a dependency of
the NexusAI backend and this model is not served by the app. It mirrors the app's torch_mlp so the two can be
compared on the same split:

* data: samples/datasets/bank_marketing.csv, target 'y', positive class 'yes' ('duration' already removed);
* split: stratified 80/20, seed 42 (the app's defaults), then 15% of the training rows for validation;
* preprocessing: median impute + standardise numeric, most-frequent impute + one-hot categorical;
* network: Dense 64 -> 32 (ReLU, dropout 0.1) -> softmax; AdamW lr 1e-3, weight decay 1e-4;
  batch 256, at most 60 epochs, early stopping on validation loss with patience 6 (best weights restored).

    py -3.13 -m venv .venv-tf && .venv-tf/Scripts/pip install tensorflow pandas scikit-learn
    .venv-tf/Scripts/python ml/tensorflow_demo/train_keras_mlp.py

Writes ml/results/keras_bank_mlp.json (metrics, history, versions) and the model to
ml/tensorflow_demo/artifacts/ (git-ignored).
"""

from __future__ import annotations

import json
import os
import platform
import random
from datetime import UTC, datetime
from pathlib import Path

os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "2")

import keras
import numpy as np
import pandas as pd
import sklearn
import tensorflow as tf
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.metrics import (
    accuracy_score,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "samples" / "datasets" / "bank_marketing.csv"
OUT = ROOT / "ml" / "results" / "keras_bank_mlp.json"
ART = ROOT / "ml" / "tensorflow_demo" / "artifacts"
SEED, TARGET, POSITIVE = 42, "y", "yes"


def main() -> None:
    random.seed(SEED)
    np.random.seed(SEED)
    keras.utils.set_random_seed(SEED)

    df = pd.read_csv(DATA)
    y = df.pop(TARGET).astype(str)
    num = [c for c in df.columns if pd.api.types.is_numeric_dtype(df[c])]
    cat = [c for c in df.columns if c not in num]
    df[num] = df[num].astype(float)
    df[cat] = df[cat].astype(str)

    Xtr, Xte, ytr, yte = train_test_split(df, y, test_size=0.2, random_state=SEED, stratify=y)
    Xfit, Xval, yfit, yval = train_test_split(Xtr, ytr, test_size=0.15, random_state=SEED, stratify=ytr)
    pre = ColumnTransformer([
        ("num", Pipeline([("impute", SimpleImputer(strategy="median")), ("scale", StandardScaler())]), num),
        ("cat", Pipeline([("impute", SimpleImputer(strategy="most_frequent")),
                          ("onehot", OneHotEncoder(handle_unknown="ignore", sparse_output=False))]), cat),
    ])
    A_fit = pre.fit_transform(Xfit).astype("float32")
    A_val, A_te = pre.transform(Xval).astype("float32"), pre.transform(Xte).astype("float32")
    classes = sorted(y.unique())
    enc = {c: i for i, c in enumerate(classes)}
    t_fit, t_val = yfit.map(enc).to_numpy(), yval.map(enc).to_numpy()

    model = keras.Sequential([
        keras.Input(shape=(A_fit.shape[1],)),
        keras.layers.Dense(64, activation="relu"), keras.layers.Dropout(0.1),
        keras.layers.Dense(32, activation="relu"), keras.layers.Dropout(0.1),
        keras.layers.Dense(len(classes), activation="softmax"),
    ])
    model.compile(optimizer=keras.optimizers.AdamW(learning_rate=1e-3, weight_decay=1e-4),
                  loss="sparse_categorical_crossentropy", metrics=["accuracy"])
    stop = keras.callbacks.EarlyStopping(monitor="val_loss", patience=6, restore_best_weights=True)
    hist = model.fit(A_fit, t_fit, validation_data=(A_val, t_val), epochs=60, batch_size=256,
                     callbacks=[stop], verbose=0, shuffle=True)

    proba = model.predict(A_te, verbose=0)
    pred = np.array(classes)[proba.argmax(axis=1)]
    pos = classes.index(POSITIVE)
    yt = yte.to_numpy()
    metrics = {
        "accuracy": accuracy_score(yt, pred),
        "precision": precision_score(yt, pred, pos_label=POSITIVE),
        "recall": recall_score(yt, pred, pos_label=POSITIVE),
        "f1": f1_score(yt, pred, pos_label=POSITIVE),
        "roc_auc": roc_auc_score(yt == POSITIVE, proba[:, pos]),
    }
    best_epoch = int(np.argmin(hist.history["val_loss"])) + 1
    ART.mkdir(parents=True, exist_ok=True)
    model.save(ART / "keras_bank_mlp.keras")
    result = {
        "trained_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "dataset": "samples/datasets/bank_marketing.csv", "rows": len(df), "target": TARGET, "positive_label": POSITIVE,
        "split": {"seed": SEED, "test_size": 0.2, "stratified": True, "validation_fraction_of_train": 0.15,
                  "train_rows": len(Xfit), "validation_rows": len(Xval), "test_rows": len(Xte)},
        "inputs_after_encoding": int(A_fit.shape[1]),
        "epochs_run": len(hist.history["loss"]), "best_epoch": best_epoch,
        "test_metrics": {k: round(float(v), 4) for k, v in metrics.items()},
        "confusion_matrix": {"labels": classes, "matrix": confusion_matrix(yt, pred, labels=classes).tolist()},
        "history": {k: [round(float(x), 5) for x in v] for k, v in hist.history.items()},
        "versions": {"python": platform.python_version(), "tensorflow": tf.__version__, "keras": keras.__version__,
                     "scikit-learn": sklearn.__version__, "pandas": pd.__version__, "numpy": np.__version__},
        "note": "Single run on CPU; TensorFlow kernels are not bit-for-bit deterministic, so metrics can differ "
                "slightly between runs.",
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: result[k] for k in ("rows", "inputs_after_encoding", "epochs_run", "best_epoch",
                                             "test_metrics", "confusion_matrix", "versions")}, indent=2))


if __name__ == "__main__":
    main()
