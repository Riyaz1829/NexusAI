from pathlib import Path

import pytest

from app.core.errors import ValidationFailed
from app.rag import answer, chunking, extract
from app.rag.answer import AnswerOut, Evidence


def test_chunking_respects_pages_and_overlap():
    pages = [extract.Page(1, 1, "alpha " * 400), extract.Page(2, 2, "beta " * 50)]
    chunks = chunking.chunk_pages(pages, 500, 100)
    assert {c.page_number for c in chunks} == {1, 2}
    assert all(len(c.text) <= 500 for c in chunks)
    assert all("beta" not in c.text for c in chunks if c.page_number == 1)
    with pytest.raises(ValueError):
        chunking.chunk_pages(pages, 500, 300)


def test_extract_pdf_pages(tmp_path: Path):
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    p = tmp_path / "t.pdf"
    c = canvas.Canvas(str(p), pagesize=A4)
    c.drawString(72, 720, "First page about revenue")
    c.showPage()
    c.drawString(72, 720, "Second page about margins")
    c.save()
    pages = extract.extract(p, "pdf")
    assert [pg.number for pg in pages] == [1, 2]
    assert "margins" in pages[1].text


def test_extract_docx_and_text(tmp_path: Path):
    import docx

    d = docx.Document()
    d.add_paragraph("Customers may be contacted three times per quarter.")
    path = tmp_path / "x.docx"
    d.save(str(path))
    pages = extract.extract(path, "docx")
    assert pages[0].number is None and "three times" in pages[0].text
    t = tmp_path / "x.txt"
    t.write_text("hello   world\n\n\n\nbye", encoding="utf-8")
    assert extract.extract(t, "txt")[0].text == "hello world\n\nbye"


def test_detect_type_magic_bytes():
    with pytest.raises(ValidationFailed):
        extract.detect_type("a.pdf", b"not a pdf")
    with pytest.raises(ValidationFailed):
        extract.detect_type("a.txt", b"%PDF-1.7")
    assert extract.detect_type("a.markdown", b"# hi") == "md"


def _ev(n: int) -> list[Evidence]:
    return [Evidence(i, f"1:1:{i}", i, 1, "f.txt", None, i, 0.2, f"text {i}") for i in range(1, n + 1)]


def test_verify_citations_rejects_unknown_blocks():
    out = AnswerOut(answerable=True, answer="Claim [1]. Other [7].", cited_blocks=[1, 9])
    valid, invalid = answer.verify_citations(out, _ev(3))
    assert [e.block for e in valid] == [1]
    assert invalid == [7, 9]


def test_extractive_answer_requires_overlap():
    ev = [Evidence(1, "v", 1, 1, "f", None, 0, 0.3, "Hotel accommodation is reimbursed up to 140 pounds per night.")]
    yes = answer.extractive_answer("What is the hotel reimbursement per night?", ev)
    assert yes.answerable and yes.cited_blocks == [1]
    no = answer.extractive_answer("Who won the football league?", ev)
    assert not no.answerable


def test_concurrent_indexing_jobs_share_one_chroma_client():
    """Regression: five background jobs creating PersistentClient at once failed with tenant/bindings errors."""
    import threading

    from app.rag import vectorstore as vs
    from app.rag.embeddings import get_embedder

    vecs = get_embedder().embed([f"concurrency probe {i}" for i in range(5)])
    vs.reset_clients()
    errors: list[BaseException] = []
    barrier = threading.Barrier(5)

    def job(i: int) -> None:
        try:
            barrier.wait()
            vs.upsert([f"9{i}:1:0"], [vecs[i]], [{"owner_id": 999, "document_id": 900 + i,
                                                               "index_version": 1}])
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=job, args=(i,)) for i in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors, errors
    assert len(vs._clients) == 1
    for i in range(5):
        vs.delete_document(900 + i)
