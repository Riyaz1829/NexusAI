"""Document lifecycle with PostgreSQL as the source of truth and ChromaDB as a derived index (docs §4.4)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, BinaryIO

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import Conflict
from app.core.logging import get_logger
from app.core.principal import Principal
from app.core.security import sha256_text
from app.db import models as m
from app.db.ownership import get_owned, owned_select
from app.db.session import SessionLocal
from app.rag import chunking, extract, vectorstore
from app.rag.embeddings import active_model_name, get_embedder
from app.services.storage import resolve_inside, safe_display_name, store_stream

log = get_logger("nexus.documents")


def create_from_upload(db: Session, p: Principal, filename: str | None, stream: BinaryIO) -> m.Document:
    display = safe_display_name(filename)
    ext = Path(display).suffix.lower().lstrip(".")
    ext = "md" if ext == "markdown" else ext
    if ext not in extract.SUPPORTED:
        from app.core.errors import ValidationFailed

        raise ValidationFailed("supported document types: PDF, TXT, MD, DOCX", code="unsupported_type")
    stored = store_stream(stream, "documents", p.owner_id, ext)
    try:
        ftype = extract.detect_type(display, stored.head)
    except Exception:
        stored.path.unlink(missing_ok=True)
        raise
    doc = m.Document(owner_id=p.owner_id, filename=display, file_path=str(stored.path),
                     mime_type=extract.SUPPORTED[ftype], file_type=ftype, size_bytes=stored.size,
                     content_sha256=stored.sha256, status="uploaded", index_version=0)
    db.add(doc)
    db.commit()
    return doc


def _set(db: Session, doc: m.Document, **fields: Any) -> None:
    for k, v in fields.items():
        setattr(doc, k, v)
    db.commit()


def index_document(document_id: int, chunk_size: int | None = None, chunk_overlap: int | None = None) -> None:
    """Run the full indexing pipeline. Idempotent and safe to retry. Uses its own session (background task)."""
    s = get_settings()
    size = chunk_size or s.chunk_size
    overlap = s.chunk_overlap if chunk_overlap is None else chunk_overlap
    with SessionLocal() as db:
        doc = db.get(m.Document, document_id)
        if doc is None or doc.status == "deleting":
            return
        reindex = doc.status == "indexed" or (doc.status == "reindexing" and doc.chunk_count > 0)
        old_version = doc.index_version if reindex else None
        new_version = doc.index_version + 1
        _set(db, doc, status="reindexing" if reindex else "extracting", error=None)
        try:
            pages = extract.extract(resolve_inside(doc.file_path), doc.file_type)
            chunks = chunking.chunk_pages(pages, size, overlap)
            rows = [m.DocumentChunk(document_id=doc.id, index_version=new_version, chunk_index=c.index,
                                    page_number=c.page_number, text=c.text, text_sha256=sha256_text(c.text),
                                    token_count=c.token_count,
                                    vector_id=vectorstore.vector_id(doc.id, new_version, c.index)) for c in chunks]
            # remove leftovers of an earlier failed attempt at this version, then write chunks in one transaction
            db.execute(delete(m.DocumentChunk).where(m.DocumentChunk.document_id == doc.id,
                                                     m.DocumentChunk.index_version == new_version))
            db.add_all(rows)
            if not reindex:
                doc.status = "embedding"
            doc.page_count = max((p.number or 0) for p in pages) or None
            db.commit()
            vectors = get_embedder().embed([r.text for r in rows])
            vectorstore.upsert([r.vector_id for r in rows], vectors, [
                {"document_id": doc.id, "owner_id": doc.owner_id, "chunk_index": r.chunk_index,
                 "page_number": r.page_number if r.page_number is not None else -1,
                 "index_version": new_version, "text_hash": r.text_sha256} for r in rows])
            # switch the live version in one update
            _set(db, doc, status="indexed", index_version=new_version, embedding_model=active_model_name(),
                 chunk_size=size, chunk_overlap=overlap, chunk_count=len(rows), error=None)
            if old_version is not None:
                db.execute(delete(m.DocumentChunk).where(m.DocumentChunk.document_id == doc.id,
                                                         m.DocumentChunk.index_version == old_version))
                db.commit()
                vectorstore.delete_document(doc.id, old_version)
            log.info("document indexed", extra={"data": {"document_id": doc.id, "chunks": len(rows),
                                                          "version": new_version}})
        except Exception as exc:
            db.rollback()
            msg = getattr(exc, "message", None) or f"{exc.__class__.__name__}: {str(exc)[:300]}"
            try:
                vectorstore.delete_document(doc.id, new_version)
            except Exception:
                log.exception("cleanup of partial vectors failed")
            db.execute(delete(m.DocumentChunk).where(m.DocumentChunk.document_id == doc.id,
                                                     m.DocumentChunk.index_version == new_version))
            # a failed re-index keeps the previous version searchable
            _set(db, doc, status="indexed" if old_version is not None else "failed", error=msg)
            log.warning("document indexing failed", extra={"data": {"document_id": doc.id, "error": msg}})


def get(db: Session, p: Principal, document_id: int, *, admin_override: bool = False) -> m.Document:
    return get_owned(db, m.Document, document_id, p, admin_override=admin_override)


def list_for(db: Session, p: Principal) -> list[m.Document]:
    return list(db.execute(owned_select(m.Document, p).where(m.Document.status != "deleting")
                           .order_by(m.Document.created_at.desc())).scalars())


def start_reindex(db: Session, doc: m.Document) -> None:
    if doc.status in ("extracting", "embedding", "reindexing", "deleting"):
        raise Conflict(f"document is {doc.status}")
    doc.status = "reindexing" if doc.status == "indexed" else "uploaded"
    db.commit()


def delete_document(db: Session, doc: m.Document) -> bool:
    """Staged deletion. Returns True when fully removed; False leaves it in 'deleting' for reconciliation."""
    doc.status = "deleting"
    db.commit()
    try:
        vectorstore.delete_document(doc.id)
        db.execute(delete(m.DocumentChunk).where(m.DocumentChunk.document_id == doc.id))
        path = resolve_inside(doc.file_path)
        db.delete(doc)
        db.commit()
        path.unlink(missing_ok=True)
        return True
    except Exception:
        db.rollback()
        log.exception("document deletion incomplete; left in 'deleting'")
        return False


def page_text(db: Session, doc: m.Document, page: int | None) -> list[dict[str, Any]]:
    q = select(m.DocumentChunk).where(m.DocumentChunk.document_id == doc.id,
                                      m.DocumentChunk.index_version == doc.index_version)
    if page is not None:
        q = q.where(m.DocumentChunk.page_number == page)
    return [{"chunk_id": c.id, "chunk_index": c.chunk_index, "page_number": c.page_number, "text": c.text}
            for c in db.execute(q.order_by(m.DocumentChunk.chunk_index)).scalars()]


def recover_interrupted() -> int:
    """At startup: jobs that were running when the process stopped are marked failed (docs §4.4)."""
    with SessionLocal() as db:
        res = db.execute(update(m.Document).where(m.Document.status.in_(["extracting", "embedding"]))
                         .values(status="failed", error="interrupted: indexing stopped before completion; retry"))
        res2 = db.execute(update(m.Document).where(m.Document.status == "reindexing")
                          .values(status="indexed", error="interrupted re-index; previous version kept"))
        db.commit()
        return int(getattr(res, "rowcount", 0) or 0) + int(getattr(res2, "rowcount", 0) or 0)


def reconcile(fix: bool = False) -> dict[str, Any]:
    """Compare PostgreSQL chunks with ChromaDB vectors for the active collection."""
    with SessionLocal() as db:
        live = {row[0]: row[1] for row in db.execute(
            select(m.DocumentChunk.vector_id, m.DocumentChunk.text_sha256)
            .join(m.Document, m.Document.id == m.DocumentChunk.document_id)
            .where(m.Document.status == "indexed", m.Document.index_version == m.DocumentChunk.index_version,
                   m.Document.embedding_model == active_model_name()))}
        stuck = [d.id for d in db.execute(select(m.Document).where(m.Document.status == "deleting")).scalars()]
        in_chroma = vectorstore.all_ids()
        orphans = sorted(in_chroma - set(live))
        missing = sorted(set(live) - in_chroma)
        metas = vectorstore.metadata_for(sorted(set(live) & in_chroma)[:5000])
        mismatched = sorted(v for v, md in metas.items() if md.get("text_hash") != live[v])
        report = {"collection": vectorstore.collection_name(), "postgres_chunks": len(live),
                  "chroma_vectors": len(in_chroma), "orphan_vectors": len(orphans), "missing_vectors": len(missing),
                  "hash_mismatches": len(mismatched), "stuck_deleting": stuck, "fixed": False}
        if fix:
            vectorstore.delete_ids(orphans)
            docs_to_reindex = {int(v.split(":")[0]) for v in missing + mismatched}
            for doc_id in docs_to_reindex:
                doc = db.get(m.Document, doc_id)
                if doc:
                    doc.status = "reindexing"
                    db.commit()
                    index_document(doc_id, doc.chunk_size, doc.chunk_overlap)
            for doc_id in stuck:
                doc = db.get(m.Document, doc_id)
                if doc:
                    delete_document(db, doc)
            report["fixed"] = True
            report["reindexed_documents"] = sorted(docs_to_reindex)
        return report
