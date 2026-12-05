import json
import subprocess
import sys

import pytest

from personal_knowledge.backup import backup_database, verify_backup
from personal_knowledge.context import get_context, search, submit_snapshot
from personal_knowledge.models import CandidateDraft, CandidateVersionRef, Project, SourceBlock, SourceDoc
from personal_knowledge.review import ConflictError, list_candidates, propose, review, revise
from personal_knowledge.store import Store


def setup_store(tmp_path):
    store = Store(tmp_path / "regression.sqlite3")
    store.register_project(Project(id="p", name="项目"))
    doc = SourceDoc(project_id="p", kind="text", uri="file:///D:/项目/材料.md", title="实验", blocks=[SourceBlock(locator="line:1", text="实验结果来自测试集")], captured_at="2026-01-01T00:00:00+00:00")
    ref = store.ingest_source(doc)
    return store, doc, ref


@pytest.mark.parametrize("command", ["backup", "verify-backup"])
def test_missing_database_never_looks_like_success(tmp_path, command):
    missing = tmp_path / "mistyped.sqlite3"
    args = [sys.executable, "-m", "personal_knowledge", command, "--db", str(missing)]
    if command == "backup":
        args += ["--output", str(tmp_path / "backup.sqlite3")]
    result = subprocess.run(args, capture_output=True)
    assert result.returncode != 0
    assert not missing.exists()


def test_budget_applies_to_all_context_bodies(tmp_path):
    store, doc, ref = setup_store(tmp_path)
    submit_snapshot(store, "p", "codex", "工作快照" * 2000, [ref])
    c = propose(store, CandidateDraft(project_id="p", text="正式知识" * 2000, refs=[ref]))
    review(store, c.id, c.revision, "approve", "human")
    packet = get_context(store, "p", "实验", max_chars=0)
    assert sum(len(k.draft.text) for k in packet.knowledge) + sum(len(s.text) for s in packet.snapshots) + sum(len(h.excerpt) for h in packet.materials) == 0
    assert packet.omitted


def test_empty_or_sentence_task_still_returns_project_materials(tmp_path):
    store, doc, ref = setup_store(tmp_path)
    assert get_context(store, "p", "").materials
    packet = get_context(store, "p", "请梳理项目实验结果并写汇报")
    assert packet.materials
    assert any("回退" in item for item in packet.unresolved)


def test_title_hit_does_not_exhaust_search_limit(tmp_path):
    store, doc, ref = setup_store(tmp_path)
    store.ingest_source(doc.model_copy(update={"uri": "file:///long.md", "blocks": [SourceBlock(locator=f"line:{i}", text="无关说明") for i in range(30)]}))
    hits = search(store, "p", "实验")
    assert len({h.ref.source_id for h in hits}) == 2
    assert len(hits) <= 2


def test_source_replay_does_not_roll_back_but_new_observation_can(tmp_path):
    store, doc, first = setup_store(tmp_path)
    new_doc = doc.model_copy(update={"captured_at": "2026-02-01T00:00:00+00:00", "blocks": [SourceBlock(locator="line:1", text="二月结论")]})
    second = store.ingest_source(new_doc)
    store.ingest_source(doc)
    assert store.current_sources("p")[0][0].revision == second.revision
    store.ingest_source(doc.model_copy(update={"captured_at": "2026-03-01T00:00:00+00:00"}))
    assert store.current_sources("p")[0][0].revision == first.revision
    body = store.read_source(first)
    assert body.uri == doc.uri and body.captured_at == doc.captured_at
    assert body.last_synced_at == "2026-03-01T00:00:00+00:00" and body.is_current


def test_approved_candidate_retry_is_idempotent(tmp_path):
    store, doc, ref = setup_store(tmp_path)
    draft = CandidateDraft(project_id="p", text="结论", refs=[ref])
    c = propose(store, draft)
    review(store, c.id, c.revision, "approve", "human")
    assert propose(store, draft).id == c.id


def test_revising_replacement_works_and_approved_list_shows_effective_version(tmp_path):
    store, doc, ref = setup_store(tmp_path)
    a = propose(store, CandidateDraft(project_id="p", text="旧结论", refs=[ref]))
    review(store, a.id, a.revision, "approve", "human")
    b = propose(store, CandidateDraft(project_id="p", text="替代结论", refs=[ref], supersedes=[CandidateVersionRef(candidate_id=a.id, revision=a.revision)]))
    review(store, b.id, b.revision, "approve", "human")
    assert [c.id for c in list_candidates(store, state="approved")] == [b.id]
    b2 = revise(store, b.id, b.revision, b.draft.model_copy(update={"text": "修订替代结论"}))
    assert list_candidates(store, state="approved")[0].revision == b.revision
    review(store, b2.id, b2.revision, "approve", "human")
    assert get_context(store, "p", "").knowledge[0].revision == b2.revision


def test_revision_cannot_resurrect_cross_id_replacement(tmp_path):
    store, doc, ref = setup_store(tmp_path)
    a = propose(store, CandidateDraft(project_id="p", text="旧结论", refs=[ref]))
    review(store, a.id, a.revision, "approve", "human")
    a2 = revise(store, a.id, a.revision, a.draft.model_copy(update={"text": "待审修订"}))
    b = propose(store, CandidateDraft(project_id="p", text="另一个替代", refs=[ref], supersedes=[CandidateVersionRef(candidate_id=a.id, revision=a.revision)]))
    review(store, b.id, b.revision, "approve", "human")
    with pytest.raises(ConflictError):
        review(store, a2.id, a2.revision, "approve", "human")


def test_backup_detects_dangling_current_pointer(tmp_path):
    store, doc, ref = setup_store(tmp_path)
    with store.connection(write=True) as db:
        db.execute("UPDATE sources SET current_revision='missing'")
    with pytest.raises(ValueError):
        verify_backup(store.db_path)


def test_backup_connections_are_closed(tmp_path):
    store, doc, ref = setup_store(tmp_path)
    path = tmp_path / "backup.sqlite3"
    backup_database(store.db_path, path)
    verify_backup(path)
    path.unlink()
    assert not path.exists()


def test_review_shows_replaced_text_and_editable_todo_fields(tmp_path):
    from test_review import client_session
    store, doc, ref = setup_store(tmp_path)
    old = propose(store, CandidateDraft(project_id="p", text="旧结论的具体内容", refs=[ref]))
    review(store, old.id, old.revision, "approve", "human")
    propose(store, CandidateDraft(project_id="p", text="待审替代", refs=[ref], supersedes=[CandidateVersionRef(candidate_id=old.id, revision=old.revision)]))
    propose(store, CandidateDraft(project_id="p", kind="todo", text="__STATE__ 待办", owner="错误人员", due_text="错误期限", refs=[ref]))
    client, _ = client_session(store)
    body = client.get("/review").text
    assert "旧结论的具体内容" in body
    assert 'id="editOwner"' in body and 'id="editDue"' in body
    assert "__STATE__ 待办" in body


def test_second_review_process_does_not_overwrite_existing_code(tmp_path):
    import socket
    store = Store(tmp_path / "review.sqlite3")
    access_file = tmp_path / "review-access.txt"
    access_file.write_text("existing-process-code", encoding="utf-8")
    with socket.socket() as occupied:
        occupied.bind(("127.0.0.1", 0))
        occupied.listen()
        result = subprocess.run([sys.executable, "-m", "personal_knowledge", "review", "--db", str(store.db_path), "--port", str(occupied.getsockname()[1])], capture_output=True, timeout=15)
    assert result.returncode != 0
    assert access_file.read_text(encoding="utf-8") == "existing-process-code"
