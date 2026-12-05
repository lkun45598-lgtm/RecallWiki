import pytest

from personal_knowledge.backup import backup_database, verify_backup
from personal_knowledge.models import CandidateDraft, Project, SourceBlock, SourceDoc
from personal_knowledge.review import list_candidates, propose, review
from personal_knowledge.store import Store


def test_backup_restores_source_revisions_and_review_state(tmp_path):
    store = Store(tmp_path / "original.sqlite3")
    store.register_project(Project(id="p", name="项目"))
    old = store.ingest_source(SourceDoc(project_id="p", kind="text", uri="file:///old.md", title="材料", blocks=[SourceBlock(locator="line:1", text="旧原文")]))
    store.ingest_source(SourceDoc(project_id="p", kind="text", uri="file:///old.md", title="材料", blocks=[SourceBlock(locator="line:1", text="新原文")]))
    c = propose(store, CandidateDraft(project_id="p", text="待审核结论", refs=[old]))
    review(store, c.id, c.revision, "approve", "human")
    backup_database(store.db_path, tmp_path / "copy.sqlite3")
    restored = Store(tmp_path / "copy.sqlite3")
    assert restored.read_source(old).text == "旧原文"
    assert list_candidates(restored, state="approved")[0].revision == c.revision
    assert verify_backup(restored.db_path)["integrity"] == "ok"


def test_interrupted_request_does_not_approve_or_duplicate(tmp_path):
    store = Store(tmp_path / "interrupted.sqlite3")
    store.register_project(Project(id="p", name="项目"))
    doc = SourceDoc(project_id="p", kind="text", uri="file:///test.md", title="材料", blocks=[SourceBlock(locator="line:1", text="结论")])
    ref = store.ingest_source(doc)
    c = propose(store, CandidateDraft(project_id="p", text="待审核", refs=[ref]))
    with pytest.raises(RuntimeError):
        with store.connection(write=True) as db:
            db.execute("UPDATE candidates SET state='approved' WHERE id=?", (c.id,))
            raise RuntimeError("模拟事务中断")
    assert list_candidates(store)[0].state == "pending"
    assert store.ingest_source(doc) == ref


def test_backup_never_overwrites_an_existing_file(tmp_path):
    store = Store(tmp_path / "original.sqlite3")
    destination = tmp_path / "existing.sqlite3"
    destination.write_bytes(b"keep-original")
    with pytest.raises(FileExistsError):
        backup_database(store.db_path, destination)
    assert destination.read_bytes() == b"keep-original"
