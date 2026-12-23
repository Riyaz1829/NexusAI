"""Text extraction with backend-derived page numbers (docs §8.2, rule 1)."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from app.core.errors import ValidationFailed

SUPPORTED = {"pdf": "application/pdf", "txt": "text/plain", "md": "text/markdown",
             "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}
PDF_MAGIC = b"%PDF-"
ZIP_MAGIC = b"PK\x03\x04"
DOCX_PARAGRAPHS_PER_SECTION = 12


@dataclass
class Page:
    number: int | None  # 1-based PDF page; None for formats without pages
    section: int        # position used when there are no pages
    text: str


def detect_type(filename: str, head: bytes) -> str:
    ext = Path(filename).suffix.lower().lstrip(".")
    if ext == "markdown":
        ext = "md"
    if ext not in SUPPORTED:
        raise ValidationFailed("supported document types: PDF, TXT, MD, DOCX", code="unsupported_type")
    if ext == "pdf" and not head.startswith(PDF_MAGIC):
        raise ValidationFailed("file is not a valid PDF", code="invalid_file")
    if ext == "docx" and not head.startswith(ZIP_MAGIC):
        raise ValidationFailed("file is not a valid DOCX", code="invalid_file")
    if ext in ("txt", "md") and (b"\x00" in head or head.startswith((PDF_MAGIC, ZIP_MAGIC))):
        raise ValidationFailed("file is not plain text", code="invalid_file")
    return ext


def clean_text(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)          # de-hyphenate line breaks
    text = re.sub(r"[ \t\f\v]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def extract(path: Path, file_type: str) -> list[Page]:
    if file_type == "pdf":
        from pypdf import PdfReader

        try:
            reader = PdfReader(str(path))
            if reader.is_encrypted:
                raise ValidationFailed("encrypted PDFs are not supported", code="encrypted_pdf")
            pages = [Page(i + 1, i + 1, clean_text(p.extract_text() or "")) for i, p in enumerate(reader.pages)]
        except ValidationFailed:
            raise
        except Exception as exc:
            raise ValidationFailed(f"could not read PDF: {exc.__class__.__name__}", code="parse_error") from exc
    elif file_type == "docx":
        import docx

        try:
            d = docx.Document(str(path))
        except Exception as exc:
            raise ValidationFailed("could not read DOCX", code="parse_error") from exc
        paras = [p.text for p in d.paragraphs if p.text.strip()]
        for t in d.tables:
            for row in t.rows:
                paras.append(" | ".join(c.text.strip() for c in row.cells))
        pages = [Page(None, i // DOCX_PARAGRAPHS_PER_SECTION + 1,
                      clean_text("\n".join(paras[i:i + DOCX_PARAGRAPHS_PER_SECTION])))
                 for i in range(0, len(paras), DOCX_PARAGRAPHS_PER_SECTION)]
    else:
        raw = path.read_bytes()
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("latin-1")
        pages = [Page(None, 1, clean_text(text))]
    pages = [p for p in pages if p.text]
    if not pages:
        raise ValidationFailed("no extractable text (scanned PDFs need OCR, which is not supported)",
                               code="no_text")
    return pages
