from pathlib import Path

import pytest
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from personal_knowledge.models import Project, SourceBlock, SourceDoc, SourceRef
from personal_knowledge.store import Store
from personal_knowledge.imports import TextUnavailableError, parse_path


def doc(text="旧结论", uri="D:/项目/说明.md"):
    return SourceDoc(project_id="p", kind="text", uri=uri, title="实验说明", blocks=[SourceBlock(locator="line:1", text=text)], captured_at="2026-12-05T12:00:00+08:00")


@pytest.fixture
def store(tmp_path):
    result = Store(tmp_path / "test.sqlite3")
    result.register_project(Project(id="p", name="项目", aliases=["实验项目"]))
    return result


def test_same_source_is_idempotent(store):
    first = store.ingest_source(doc())
    assert store.ingest_source(doc()) == first
    assert len(store.source_versions(first.source_id)) == 1


def test_revision_keeps_old_text(store):
    old = store.ingest_source(doc())
    new = store.ingest_source(doc("新结论"))
    assert old.source_id == new.source_id and old.revision != new.revision
    assert store.read_source(old).text == "旧结论"
    assert store.read_source(new).text == "新结论"


def test_pdf_page_locator(store, tmp_path):
    path = tmp_path / "pages.pdf"
    writer = PdfWriter()
    font = writer._add_object(DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"), NameObject("/BaseFont"): NameObject("/Helvetica")}))
    for text in ("FIRST", "SECOND"):
        page = writer.add_blank_page(width=300, height=300)
        page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
        stream = DecodedStreamObject()
        stream.set_data(f"BT /F1 12 Tf 20 200 Td ({text}) Tj ET".encode())
        page[NameObject("/Contents")] = writer._add_object(stream)
    writer.write(path)
    ref = store.ingest_source(parse_path(path, "p"))
    page_ref = SourceRef(source_id=ref.source_id, revision=ref.revision, locator="page:2")
    assert "SECOND" in store.read_source(page_ref).text
    assert page_ref.locator == "page:2"


def test_scanned_pdf_is_unavailable(tmp_path):
    path = tmp_path / "scan.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=300, height=300)
    writer.write(path)
    with pytest.raises(TextUnavailableError):
        parse_path(path, "p")


def test_cross_project_source_collision_is_rejected(store):
    store.ingest_source(doc())
    store.register_project(Project(id="other", name="其他"))
    other = doc().model_copy(update={"project_id": "other"})
    with pytest.raises(ValueError):
        store.ingest_source(other)


def test_unknown_locator_is_not_substituted(store):
    ref = store.ingest_source(doc())
    with pytest.raises(KeyError):
        store.read_source(ref.model_copy(update={"locator": "line:999"}))
