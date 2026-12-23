"""Server-side file storage. User-supplied names are never used in paths."""

from __future__ import annotations

import hashlib
import os
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from app.core.config import get_settings
from app.core.errors import ValidationFailed

CHUNK = 1 << 20


@dataclass
class StoredFile:
    path: Path
    size: int
    sha256: str
    head: bytes


def safe_display_name(name: str | None) -> str:
    base = os.path.basename((name or "upload").replace("\\", "/"))
    cleaned = "".join(ch for ch in base if ch.isprintable() and ch not in '<>:"/\\|?*').strip(". ")
    return cleaned[:200] or "upload"


def store_stream(stream: BinaryIO, area: str, owner_id: int, ext: str) -> StoredFile:
    """Stream to disk with a size limit and hash, under data_dir/uploads/<area>/<owner>/."""
    s = get_settings()
    folder = s.path("uploads", area, str(owner_id))
    dest = folder / f"{uuid.uuid4().hex}.{ext}"
    h = hashlib.sha256()
    size = 0
    head = b""
    try:
        with open(dest, "wb") as out:
            while block := stream.read(CHUNK):
                size += len(block)
                if size > s.max_upload_bytes:
                    raise ValidationFailed(f"file exceeds {s.max_upload_mb} MB", code="file_too_large",
                                           status_code=413)
                if len(head) < 8192:
                    head += block[: 8192 - len(head)]
                h.update(block)
                out.write(block)
        if size == 0:
            raise ValidationFailed("file is empty", code="empty_file")
    except Exception:
        dest.unlink(missing_ok=True)
        raise
    return StoredFile(dest, size, h.hexdigest(), head)


def resolve_inside(path_str: str) -> Path:
    """Guard against path traversal for paths read back from the database."""
    root = get_settings().data_dir.resolve()
    p = Path(path_str).resolve()
    if root not in p.parents and p != root:
        raise ValidationFailed("file path outside storage root", code="bad_path", status_code=500)
    return p
