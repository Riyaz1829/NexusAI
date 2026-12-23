"""PyTorch MLP for tabular data: manual training loop, validation split, early stopping,
state_dict persistence loaded with weights_only=True (docs §7.4)."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import torch
from torch import nn


@dataclass
class MLPConfig:
    hidden: list[int] = field(default_factory=lambda: [64, 32])
    dropout: float = 0.1
    lr: float = 1e-3
    weight_decay: float = 1e-4
    batch_size: int = 256
    max_epochs: int = 60
    patience: int = 6
    val_fraction: float = 0.15


class MLP(nn.Module):
    def __init__(self, n_in: int, n_out: int, hidden: list[int], dropout: float) -> None:
        super().__init__()
        layers: list[nn.Module] = []
        prev = n_in
        for h in hidden:
            layers += [nn.Linear(prev, h), nn.ReLU(), nn.Dropout(dropout)]
            prev = h
        layers.append(nn.Linear(prev, n_out))
        self.net = nn.Sequential(*layers)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.net(x)


class TorchTabularModel:
    """Fitted preprocessor + MLP. Classification uses cross-entropy; regression uses MSE on a standardised target."""

    def __init__(self, task: str, preprocessor: Any, config: MLPConfig, seed: int) -> None:
        self.task = task
        self.pre = preprocessor
        self.config = config
        self.seed = seed
        self.classes_: list[Any] = []
        self.y_mean = 0.0
        self.y_std = 1.0
        self.net: MLP | None = None
        self.history: list[dict[str, float]] = []
        self.best_epoch = 0

    def _x(self, X: Any) -> torch.Tensor:
        return torch.tensor(np.asarray(self.pre.transform(X), dtype=np.float32))

    def fit(self, X: Any, y: Any) -> TorchTabularModel:
        torch.manual_seed(self.seed)
        rng = np.random.default_rng(self.seed)
        xt = np.asarray(self.pre.fit_transform(X), dtype=np.float32)
        y = np.asarray(y)
        if self.task == "classification":
            self.classes_ = sorted(set(y.tolist()))
            idx = {c: i for i, c in enumerate(self.classes_)}
            yt = np.array([idx[v] for v in y], dtype=np.int64)
            n_out = len(self.classes_)
            loss_fn: nn.Module = nn.CrossEntropyLoss()
        else:
            yf = y.astype(np.float32)
            self.y_mean, self.y_std = float(yf.mean()), float(yf.std() or 1.0)
            yt = ((yf - self.y_mean) / self.y_std).astype(np.float32)
            n_out = 1
            loss_fn = nn.MSELoss()
        perm = rng.permutation(len(xt))
        n_val = max(1, int(len(xt) * self.config.val_fraction))
        val_idx, tr_idx = perm[:n_val], perm[n_val:]
        xtr, ytr = torch.tensor(xt[tr_idx]), torch.tensor(yt[tr_idx])
        xva, yva = torch.tensor(xt[val_idx]), torch.tensor(yt[val_idx])
        self.net = MLP(xt.shape[1], n_out, self.config.hidden, self.config.dropout)
        opt = torch.optim.AdamW(self.net.parameters(), lr=self.config.lr, weight_decay=self.config.weight_decay)
        best, best_state, bad = float("inf"), None, 0
        g = torch.Generator().manual_seed(self.seed)
        for epoch in range(1, self.config.max_epochs + 1):
            self.net.train()
            order = torch.randperm(len(xtr), generator=g)
            total = 0.0
            for i in range(0, len(order), self.config.batch_size):
                b = order[i:i + self.config.batch_size]
                opt.zero_grad()
                out = self.net(xtr[b])
                loss = loss_fn(out if self.task == "classification" else out.squeeze(1), ytr[b])
                loss.backward()
                opt.step()
                total += loss.item() * len(b)
            self.net.eval()
            with torch.no_grad():
                vo = self.net(xva)
                vloss = float(loss_fn(vo if self.task == "classification" else vo.squeeze(1), yva))
            self.history.append({"epoch": epoch, "train_loss": round(total / len(xtr), 6), "val_loss": round(vloss, 6)})
            if vloss < best - 1e-5:
                best, bad, self.best_epoch = vloss, 0, epoch
                best_state = {k: v.detach().clone() for k, v in self.net.state_dict().items()}
            else:
                bad += 1
                if bad >= self.config.patience:
                    break
        if best_state is not None:
            self.net.load_state_dict(best_state)
        self.net.eval()
        return self

    def _raw(self, X: Any) -> torch.Tensor:
        assert self.net is not None
        with torch.no_grad():
            return self.net(self._x(X))

    def predict_proba(self, X: Any) -> np.ndarray:
        return torch.softmax(self._raw(X), dim=1).numpy()

    def predict(self, X: Any) -> np.ndarray:
        if self.task == "classification":
            idx = self.predict_proba(X).argmax(axis=1)
            return np.array([self.classes_[i] for i in idx])
        return self._raw(X).squeeze(1).numpy() * self.y_std + self.y_mean

    # persistence ---------------------------------------------------------------
    def save(self, folder: Path) -> list[Path]:
        assert self.net is not None
        folder.mkdir(parents=True, exist_ok=True)
        joblib.dump(self.pre, folder / "preprocessor.joblib")
        torch.save(self.net.state_dict(), folder / "model.pt")
        n_in = self.net.net[0].in_features  # type: ignore[union-attr]
        meta = {"task": self.task, "config": asdict(self.config), "seed": self.seed, "classes": self.classes_,
                "y_mean": self.y_mean, "y_std": self.y_std, "n_in": n_in,
                "n_out": len(self.classes_) if self.task == "classification" else 1, "best_epoch": self.best_epoch}
        (folder / "meta.json").write_text(json.dumps(meta, default=str), encoding="utf-8")
        return [folder / "preprocessor.joblib", folder / "model.pt", folder / "meta.json"]

    @classmethod
    def load(cls, folder: Path) -> TorchTabularModel:
        meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
        obj = cls(meta["task"], joblib.load(folder / "preprocessor.joblib"), MLPConfig(**meta["config"]), meta["seed"])
        obj.classes_, obj.y_mean, obj.y_std, obj.best_epoch = meta["classes"], meta["y_mean"], meta["y_std"], meta["best_epoch"]
        obj.net = MLP(meta["n_in"], meta["n_out"], obj.config.hidden, obj.config.dropout)
        obj.net.load_state_dict(torch.load(folder / "model.pt", weights_only=True))
        obj.net.eval()
        return obj
