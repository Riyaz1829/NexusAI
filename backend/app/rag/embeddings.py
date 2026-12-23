"""Embedding providers.

sentence-transformers: the real local model (default).
hashing: deterministic feature-hashing vectors for fast tests only. It is lexical, not
semantic, and is never the default.
"""

from __future__ import annotations

import hashlib
import re
import threading
from functools import lru_cache
from typing import Protocol

import numpy as np

from app.core.config import get_settings


class Embedder(Protocol):
    name: str
    dim: int

    def embed(self, texts: list[str]) -> list[list[float]]: ...


class SentenceTransformerEmbedder:
    def __init__(self, model_name: str) -> None:
        from sentence_transformers import SentenceTransformer

        self.name = model_name
        self._model = SentenceTransformer(model_name, device="cpu")
        dim = self._model.get_sentence_embedding_dimension()
        self.dim = int(dim or 384)

    def embed(self, texts: list[str]) -> list[list[float]]:
        vecs = self._model.encode(texts, batch_size=32, normalize_embeddings=True, show_progress_bar=False)
        return [v.astype(float).tolist() for v in vecs]


TOKEN = re.compile(r"[a-z0-9]+")


class HashingEmbedder:
    name = "hashing-384"
    dim = 384

    def embed(self, texts: list[str]) -> list[list[float]]:
        out = []
        for t in texts:
            v = np.zeros(self.dim)
            for tok in TOKEN.findall(t.lower()):
                h = int(hashlib.blake2b(tok.encode(), digest_size=8).hexdigest(), 16)
                v[h % self.dim] += 1.0 if (h >> 9) & 1 else -1.0
            n = np.linalg.norm(v)
            out.append((v / n if n else v).tolist())
        return out


@lru_cache(maxsize=2)
def _build(provider: str, model: str) -> Embedder:
    if provider == "hashing":
        return HashingEmbedder()
    return SentenceTransformerEmbedder(model)


_build_lock = threading.Lock()


def get_embedder() -> Embedder:
    s = get_settings()
    with _build_lock:  # concurrent indexing jobs must not load the model twice at once
        return _build(s.embedding_provider, s.embedding_model)


def active_model_name() -> str:
    s = get_settings()
    return HashingEmbedder.name if s.embedding_provider == "hashing" else s.embedding_model
