"""ChromaDB access. ChromaDB is a derived, rebuildable index; PostgreSQL is the source of truth (docs §4.4)."""

from __future__ import annotations

import re
import threading
from typing import Any

from app.core.config import get_settings
from app.rag.embeddings import active_model_name


def collection_name(model: str | None = None) -> str:
    slug = re.sub(r"[^A-Za-z0-9]+", "-", (model or active_model_name()).split("/")[-1]).strip("-")
    return f"chunks__{slug}__{get_settings().collection_version}"[:63]


def vector_id(document_id: int, index_version: int, chunk_index: int) -> str:
    return f"{document_id}:{index_version}:{chunk_index}"


# Chroma's client/system initialisation is not thread-safe: concurrent background indexing jobs creating
# PersistentClient at the same moment fail with "Could not connect to tenant" / RustBindingsAPI errors.
# One client per path, created and its collections resolved under a lock.
_lock = threading.Lock()
_clients: dict[str, Any] = {}
_collections: dict[tuple[str, str], Any] = {}


def client() -> Any:
    path = str(get_settings().path("chroma"))
    with _lock:
        if path not in _clients:
            import chromadb
            from chromadb.config import Settings as ChromaSettings

            _clients[path] = chromadb.PersistentClient(path=path, settings=ChromaSettings(anonymized_telemetry=False))
        return _clients[path]


def collection(model: str | None = None) -> Any:
    name = collection_name(model)
    c = client()
    key = (str(get_settings().path("chroma")), name)
    with _lock:
        if key not in _collections:
            _collections[key] = c.get_or_create_collection(
                name=name, metadata={"hnsw:space": "cosine", "embedding_model": model or active_model_name()},
                embedding_function=None)
        return _collections[key]


def reset_clients() -> None:
    """Tests: forget cached clients after the data directory changes."""
    with _lock:
        _clients.clear()
        _collections.clear()


def upsert(ids: list[str], embeddings: list[list[float]], metadatas: list[dict[str, Any]], batch: int = 128) -> None:
    col = collection()
    for i in range(0, len(ids), batch):
        col.upsert(ids=ids[i:i + batch], embeddings=embeddings[i:i + batch], metadatas=metadatas[i:i + batch])


def delete_document(document_id: int, index_version: int | None = None, model: str | None = None) -> None:
    where: dict[str, Any] = {"document_id": document_id}
    if index_version is not None:
        where = {"$and": [{"document_id": document_id}, {"index_version": index_version}]}
    collection(model).delete(where=where)


def query(embedding: list[float], owner_id: int, k: int, document_ids: list[int] | None = None) -> list[dict[str, Any]]:
    where: dict[str, Any] = {"owner_id": owner_id}
    if document_ids:
        where = {"$and": [{"owner_id": owner_id}, {"document_id": {"$in": document_ids}}]}
    res = collection().query(query_embeddings=[embedding], n_results=k, where=where,
                             include=["metadatas", "distances"])
    ids = res.get("ids", [[]])[0]
    metas = res.get("metadatas", [[]])[0]
    dists = res.get("distances", [[]])[0]
    return [{"vector_id": i, "metadata": md or {}, "distance": float(d)} for i, md, d in zip(ids, metas, dists, strict=False)]


def all_ids(model: str | None = None) -> set[str]:
    col = collection(model)
    out: set[str] = set()
    offset = 0
    while True:
        res = col.get(include=[], limit=1000, offset=offset)
        batch = res.get("ids", [])
        out.update(batch)
        if len(batch) < 1000:
            return out
        offset += 1000


def metadata_for(ids: list[str]) -> dict[str, dict[str, Any]]:
    if not ids:
        return {}
    res = collection().get(ids=ids, include=["metadatas"])
    return {i: (md or {}) for i, md in zip(res.get("ids", []), res.get("metadatas", []), strict=False)}


def delete_ids(ids: list[str]) -> None:
    if ids:
        collection().delete(ids=ids)
