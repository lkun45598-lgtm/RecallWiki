from mcp.server.mcpserver import MCPServer
from mcp_types import ToolAnnotations

from . import context
from .models import Candidate, CandidateDraft, ContextPacket, Project, SearchHit, Snapshot, SourceBlock, SourceRef
from .review import propose as propose_candidate
from .store import Store


def make_server(store: Store) -> MCPServer:
    server = MCPServer("personal-knowledge", version="0.1.0", instructions="共享项目上下文。先解析项目，再读上下文和原文。reported 为工作自报，pending 为待审，不是已确认事实。仅人能通过独立审核页确认长期知识。", log_level="WARNING")
    read_only = ToolAnnotations(read_only_hint=True, destructive_hint=False, open_world_hint=False)
    write = ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=False)

    @server.tool(annotations=read_only)
    def resolve_project(name_or_path: str) -> Project:
        """按项目 ID、名称或别名唯一解析项目；有歧义时报错，不猜选。"""
        return context.resolve_project(store, name_or_path)

    @server.tool(annotations=read_only)
    def search(project_id: str, query: str, limit: int = 20) -> list[SearchHit]:
        """在指定项目当前来源中检索，返回可展开的版本定位。"""
        if not 1 <= limit <= 100:
            raise ValueError("limit 必须为 1..100")
        return context.search(store, project_id, query, limit)

    @server.tool(annotations=read_only)
    def read_source(ref: SourceRef) -> SourceBlock:
        """读取指定来源版本的正文，不依赖客户端访问原始本地路径。"""
        return store.read_source(ref)

    @server.tool(annotations=read_only)
    def get_context(project_id: str, task_text: str = "", max_chars: int = 6000) -> ContextPacket:
        """读取已确认知识、带时间的自报进展和相关原文索引；未审核内容不算正式知识。"""
        if not 0 <= max_chars <= 50000:
            raise ValueError("max_chars 必须为 0..50000")
        return context.get_context(store, project_id, task_text, max_chars)

    @server.tool(annotations=write)
    def submit_snapshot(project_id: str, author: str, text: str, refs: list[SourceRef]) -> Snapshot:
        """提交带原文依据的工作快照，永远标为 reported，不升级为已确认结论。"""
        return context.submit_snapshot(store, project_id, author, text, refs)

    @server.tool(annotations=write)
    def propose(draft: CandidateDraft) -> Candidate:
        """提交少量最终结论或待办供用户审核，不能通过此工具批准。"""
        return propose_candidate(store, draft)

    return server


def serve_stdio(store: Store) -> None:
    make_server(store).run(transport="stdio")
