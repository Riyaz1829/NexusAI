from app.services.reports import ReportDoc, Section, source_label, to_markdown


def test_sources_and_paragraphs_render_as_readable_markdown() -> None:
    doc = ReportDoc("T", "dataset", "s", [Section("Narrative", ["First paragraph.\n\n- item", "Checked note."])],
                    [{"type": "dataset", "id": 1, "version": 2, "sha256": "a" * 64},
                     {"type": "document", "id": 4, "page": 3, "chunk_id": 9}])
    md = to_markdown(doc)
    assert "- item\n\nChecked note." in md  # a note is never merged into the model's list item
    assert "- dataset #1, version 2, sha256 aaaaaaaaaaaaaaaa..." in md
    assert "- document #4, page 3, chunk id 9" in md
    assert "{'type'" not in md


def test_source_label_tolerates_missing_fields() -> None:
    assert source_label({}) == "source #?"
