"""Ownership resolution and cross-user isolation (docs §7.2).

Root entities have owner_id. Children are always loaded through their parent, so a
child is visible only if its parent is. A resource owned by someone else raises
NotFound (404), never Forbidden, so ids cannot be probed.
"""

from __future__ import annotations

from typing import Any, TypeVar, cast

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.principal import Principal
from app.db import models as m

T = TypeVar("T")


class NotFound(Exception):
    def __init__(self, what: str) -> None:
        super().__init__(f"{what} not found")
        self.what = what


ROOTS: tuple[type, ...] = (m.ApiKey, m.Dataset, m.Document, m.MLModel, m.ChatSession, m.AgentRun, m.A2ATask, m.Report)


def get_owned(db: Session, model: type[T], obj_id: object, principal: Principal, *,  # noqa: UP047
              admin_override: bool = False) -> T:
    """Load a root entity owned by the principal's workspace.

    admin_override=True is used only for the Admin exceptions in docs §7.2
    (metadata listing, deletion, key revocation). Callers must audit those uses.
    """
    assert model in ROOTS, f"{model.__name__} is not a root entity"
    obj = db.get(model, obj_id)
    if obj is None:
        raise NotFound(model.__name__)
    owner = cast(Any, obj).owner_id
    if owner != principal.owner_id and not (admin_override and principal.is_admin):
        raise NotFound(model.__name__)
    return obj


def owned_select(model: type[T], principal: Principal):  # type: ignore[no-untyped-def]  # noqa: UP047
    assert model in ROOTS
    return select(model).where(cast(Any, model).owner_id == principal.owner_id)


def get_chunk_for_owner(db: Session, vector_id: str, owner_id: int) -> tuple[m.DocumentChunk, m.Document] | None:
    row = db.execute(
        select(m.DocumentChunk, m.Document)
        .join(m.Document, m.Document.id == m.DocumentChunk.document_id)
        .where(m.DocumentChunk.vector_id == vector_id, m.Document.owner_id == owner_id)
    ).first()
    return (row[0], row[1]) if row else None
