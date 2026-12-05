import asyncio
import json
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from personal_knowledge.models import Project, SourceBlock, SourceDoc
from personal_knowledge.store import Store


def prepared(tmp_path):
    db = tmp_path / "mcp.sqlite3"
    store = Store(db)
    store.register_project(Project(id="p", name="项目"))
    ref = store.ingest_source(SourceDoc(project_id="p", kind="text", uri="file:///D:/Windows-only/实验.md", title="实验", blocks=[SourceBlock(locator="line:1", text="跨机器可读正文")]))
    return db, ref


async def with_session(db, callback):
    params = StdioServerParameters(command=sys.executable, args=["-m", "personal_knowledge", "mcp", "--db", str(db)], env={"PYTHONIOENCODING": "utf-8"})
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            return await callback(session)


def structured(result):
    if result.structured_content:
        return result.structured_content
    return json.loads(result.content[0].text)


def test_tool_list_has_no_approval(tmp_path):
    db, ref = prepared(tmp_path)
    async def check(session):
        names = {t.name for t in (await session.list_tools()).tools}
        assert names == {"resolve_project", "search", "read_source", "get_context", "submit_snapshot", "propose"}
        assert {"review", "approve"}.isdisjoint(names)
    asyncio.run(with_session(db, check))


def test_separate_sessions_read_same_revision(tmp_path):
    db, ref = prepared(tmp_path)
    async def check(session):
        return structured(await session.call_tool("get_context", {"project_id": "p", "task_text": "实验"}))
    first = asyncio.run(with_session(db, check))
    second = asyncio.run(with_session(db, check))
    assert first["context_revision"] == second["context_revision"]


def test_read_source_returns_body_not_only_path(tmp_path):
    db, ref = prepared(tmp_path)
    async def check(session):
        result = await session.call_tool("read_source", {"ref": ref.model_dump()})
        assert not result.is_error
        assert structured(result)["text"] == "跨机器可读正文"
    asyncio.run(with_session(db, check))


def test_bad_reference_fails_explicitly(tmp_path):
    db, ref = prepared(tmp_path)
    async def check(session):
        result = await session.call_tool("read_source", {"ref": ref.model_copy(update={"revision": "unknown"}).model_dump()})
        assert result.is_error
    asyncio.run(with_session(db, check))
