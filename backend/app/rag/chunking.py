"""Chunking with configurable size and overlap. Chunks never cross a page boundary,
so every chunk has exactly one page number."""

from __future__ import annotations

from dataclasses import dataclass

from langchain_text_splitters import RecursiveCharacterTextSplitter

from app.rag.extract import Page


@dataclass
class Chunk:
    index: int
    page_number: int | None
    section: int
    text: str

    @property
    def token_count(self) -> int:
        return max(1, len(self.text.split()))


def chunk_pages(pages: list[Page], size: int, overlap: int) -> list[Chunk]:
    if not 100 <= size <= 4000:
        raise ValueError("chunk_size must be between 100 and 4000")
    if not 0 <= overlap < size // 2:
        raise ValueError("chunk_overlap must be >= 0 and less than half of chunk_size")
    splitter = RecursiveCharacterTextSplitter(chunk_size=size, chunk_overlap=overlap,
                                              separators=["\n\n", "\n", ". ", " ", ""])
    out: list[Chunk] = []
    for page in pages:
        for piece in splitter.split_text(page.text):
            if piece.strip():
                out.append(Chunk(len(out), page.number, page.section, piece.strip()))
    return out
