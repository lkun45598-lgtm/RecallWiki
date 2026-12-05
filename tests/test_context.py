from personal_knowledge.context import AmbiguousProjectError, get_context, resolve_project, search, submit_snapshot
from personal_knowledge.models import Project, SourceBlock, SourceDoc, SourceRef


def make_store(tmp_path):
    from personal_knowledge.store import Store

    store = Store(tmp_path / "context.sqlite3")
    store.register_project(Project(id="agentbenchmark", name="Agent Benchmark", aliases=["benchmark", "科研 Agent"]))
    store.register_project(Project(id="other", name="其他项目", aliases=["benchmark"]))
    store.ingest_source(
        SourceDoc(
            project_id="agentbenchmark",
            kind="text",
            uri="file:///agent.md",
            title="Agent 研究",
            blocks=[SourceBlock(locator="line:1", text="实验 Re=100 baseline"), SourceBlock(locator="line:2", text="未定：是否加入额外数据")],
            captured_at="2026-12-05T10:00:00+08:00",
        )
    )
    return store


def test_chinese_short_term_and_identifier(tmp_path):
    store = make_store(tmp_path)
    assert search(store, "agentbenchmark", "实验")[0].project_id == "agentbenchmark"
    assert search(store, "agentbenchmark", "Re100")[0].project_id == "agentbenchmark"


def test_ambiguous_project_requires_choice(tmp_path):
    store = make_store(tmp_path)
    try:
        resolve_project(store, "benchmark")
    except AmbiguousProjectError as exc:
        assert {p.id for p in exc.projects} == {"agentbenchmark", "other"}
    else:
        raise AssertionError("expected project ambiguity")


def test_reported_snapshot_keeps_status_and_time(tmp_path):
    store = make_store(tmp_path)
    ref = search(store, "agentbenchmark", "实验")[0].ref
    snapshot = submit_snapshot(store, "agentbenchmark", "codex", "已检查代码", [ref])
    assert snapshot.status == "reported"
    assert snapshot.captured_at.endswith("+00:00")


def test_context_budget_keeps_source_refs(tmp_path):
    store = make_store(tmp_path)
    packet = get_context(store, "agentbenchmark", "实验", max_chars=12)
    assert packet.materials[0].ref.source_id
    assert "未展开" in packet.unresolved[0]
