import pytest
from fastapi.testclient import TestClient

from personal_knowledge.context import get_context
from personal_knowledge.models import CandidateDraft, CandidateVersionRef, Project, SourceBlock, SourceDoc
from personal_knowledge.review import ConflictError, create_review_app, list_candidates, propose, review, revise
from personal_knowledge.store import Store


@pytest.fixture
def prepared(tmp_path):
    store = Store(tmp_path / "review.sqlite3")
    store.register_project(Project(id="p", name="科研项目"))
    ref = store.ingest_source(SourceDoc(project_id="p", kind="text", uri="file:///test.md", title="结果", blocks=[SourceBlock(locator="line:1", text="仅通过代码检查，实验待验证")]))
    draft = CandidateDraft(project_id="p", text="已通过代码检查，尚需验证实验", refs=[ref])
    return store, draft


def client_session(store):
    client = TestClient(create_review_app(store, access_token="test-only-code"), base_url="http://127.0.0.1:8765")
    response = client.post("/login", json={"token": "test-only-code"}, headers={"origin": "http://127.0.0.1:8765"})
    assert response.status_code == 200
    return client, {"origin": "http://127.0.0.1:8765", "x-csrf-token": response.json()["csrf"]}


def test_stale_approval_conflicts(prepared):
    store, draft = prepared
    candidate = propose(store, draft)
    client, headers = client_session(store)
    revise(store, candidate.id, candidate.revision, draft.model_copy(update={"text": "修订后的结论"}))
    response = client.post(f"/review/{candidate.id}", json={"expected_revision": candidate.revision, "action": "approve"}, headers=headers)
    assert response.status_code == 409
    assert get_context(store, "p", "").knowledge == []


def test_revision_resets_pending(prepared):
    store, draft = prepared
    candidate = propose(store, draft)
    review(store, candidate.id, candidate.revision, "approve", "human")
    revised = revise(store, candidate.id, candidate.revision, draft.model_copy(update={"text": "新增信息"}))
    assert revised.state == "pending"
    assert revised.revision != candidate.revision


def test_todo_missing_owner_stays_none(prepared):
    store, draft = prepared
    candidate = propose(store, draft.model_copy(update={"kind": "todo"}))
    assert candidate.draft.owner is None and candidate.draft.due_text is None
    review(store, candidate.id, candidate.revision, "approve", "human")
    assert get_context(store, "p", "").knowledge == []


def test_approve_does_not_mark_scientifically_verified(prepared):
    store, draft = prepared
    candidate = propose(store, draft)
    approved = review(store, candidate.id, candidate.revision, "approve", "human")
    assert approved.draft.validation == "unverified"


def test_external_or_missing_review_session_rejected(prepared):
    store, draft = prepared
    candidate = propose(store, draft)
    client = TestClient(create_review_app(store, access_token="test-only-code"), base_url="http://127.0.0.1:8765")
    payload = {"expected_revision": candidate.revision, "action": "approve"}
    assert client.post(f"/review/{candidate.id}", json=payload).status_code == 403
    client, headers = client_session(store)
    headers["origin"] = "https://external.example"
    assert client.post(f"/review/{candidate.id}", json=payload, headers=headers).status_code == 403


def test_context_excludes_pending_and_superseded_knowledge(prepared):
    store, draft = prepared
    first = propose(store, draft)
    assert get_context(store, "p", "").knowledge == []
    review(store, first.id, first.revision, "approve", "human")
    new = propose(store, draft.model_copy(update={"text": "替代结论", "supersedes": [CandidateVersionRef(candidate_id=first.id, revision=first.revision)]}))
    assert [k.id for k in get_context(store, "p", "").knowledge] == [first.id]
    review(store, new.id, new.revision, "approve", "human")
    assert [k.id for k in get_context(store, "p", "").knowledge] == [new.id]


def test_cross_project_references_rejected(prepared):
    store, draft = prepared
    store.register_project(Project(id="other", name="其他"))
    with pytest.raises(ValueError):
        propose(store, draft.model_copy(update={"project_id": "other"}))


def test_double_approval_is_rejected(prepared):
    store, draft = prepared
    candidate = propose(store, draft)
    review(store, candidate.id, candidate.revision, "approve", "human")
    with pytest.raises(ConflictError):
        review(store, candidate.id, candidate.revision, "approve", "human")


def test_evidence_is_escaped_and_readable(prepared):
    store, draft = prepared
    propose(store, draft.model_copy(update={"text": "<script>alert(1)</script>"}))
    client, headers = client_session(store)
    response = client.get("/review")
    assert response.status_code == 200
    assert "&lt;script&gt;" in response.text
    assert "仅通过代码检查" in response.text
