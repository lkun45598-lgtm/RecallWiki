import re
import unicodedata

from .models import ContextPacket, SearchHit, Snapshot, SourceRef, now
from .store import Store, digest


class AmbiguousProjectError(ValueError):
    def __init__(self, projects):
        self.projects = projects
        super().__init__("项目名称或别名不唯一：" + ", ".join(p.id for p in projects))


def _compact(value: str) -> str:
    value = unicodedata.normalize("NFKC", value).casefold()
    return re.sub(r"[^\w\u4e00-\u9fff]+", "", value)


def resolve_project(store: Store, name_or_path: str):
    needle = _compact(name_or_path)
    projects = [p for p in store.projects() if needle in {_compact(p.id), _compact(p.name), *(_compact(a) for a in p.aliases)}]
    if not projects:
        raise KeyError(f"无法识别项目：{name_or_path}")
    if len(projects) != 1:
        raise AmbiguousProjectError(projects)
    return projects[0]


def _hit(store, ref, doc, text):
    meta = store.read_source(ref)
    return SearchHit(ref=ref, project_id=doc.project_id, title=doc.title, excerpt=text[:300], uri=doc.uri, captured_at=doc.captured_at, last_synced_at=meta.last_synced_at)


def search(store: Store, project_id: str, query: str, limit: int = 20) -> list[SearchHit]:
    terms = [_compact(t) for t in query.split() if _compact(t)]
    if not terms:
        return []
    hits = []
    for ref, doc in store.current_sources(project_id):
        title_match = all(t in _compact(doc.title) for t in terms)
        matching = [b for b in doc.blocks if all(t in _compact(b.text) for t in terms)]
        if title_match:
            text = matching[0].text if matching else "\n".join(b.text for b in doc.blocks)
            hits.append(_hit(store, ref, doc, text))
        elif matching:
            block = matching[0]
            hits.append(_hit(store, ref.model_copy(update={"locator": block.locator}), doc, block.text))
    hits.sort(key=lambda h: (0 if _compact(query) in _compact(h.title) else 1, h.title, h.ref.source_id))
    return hits[:limit]


def submit_snapshot(store: Store, project_id: str, author: str, text: str, refs: list[SourceRef]) -> Snapshot:
    store.validate_refs(project_id, refs)
    return store.save_snapshot(Snapshot(id="", project_id=project_id, author=author, text=text, refs=refs, captured_at=now()))


def get_context(store: Store, project_id: str, task_text: str, max_chars: int = 6000) -> ContextPacket:
    store.require_project(project_id)
    if max_chars < 0:
        raise ValueError("max_chars 不能为负数")
    sources = store.current_sources(project_id)
    materials = search(store, project_id, task_text) if task_text.strip() else []
    unresolved, omitted = [], []
    if not materials:
        if task_text.strip() and sources:
            unresolved.append("任务整句未精确命中，已回退项目材料索引；可用短词继续搜索。")
        materials = [_hit(store, ref, doc, "\n".join(b.text for b in doc.blocks)) for ref, doc in sources[:20]]
        if len(sources) > 20:
            unresolved.append(f"项目共 {len(sources)} 份来源，当前展示前 20 份；其余请按短词检索。")
    snapshots = store.latest_snapshots(project_id)
    knowledge = store.current_approved_knowledge(project_id)
    revision = digest([project_id, task_text, [p.model_dump() for p in store.projects()], [[r.model_dump(), store.read_source(r).last_synced_at] for r, _ in sources], [s.model_dump() for s in snapshots], [k.model_dump() for k in knowledge]])
    remaining = max_chars

    def consume(text):
        nonlocal remaining
        if len(text) > remaining:
            return False
        remaining -= len(text)
        return True

    kept_knowledge, kept_snapshots, kept_materials = [], [], []
    for kind, items, kept in [("knowledge", knowledge, kept_knowledge), ("snapshot", snapshots, kept_snapshots)]:
        for item in items:
            text = item.draft.text if kind == "knowledge" else item.text
            if consume(text):
                kept.append(item)
            else:
                omitted.append({"kind": kind, "id": item.id, "revision": getattr(item, "revision", None), "status": item.state if kind == "knowledge" else item.status, "refs": [r.model_dump() for r in (item.draft.refs if kind == "knowledge" else item.refs)], "characters": len(text)})
                unresolved.append(f"未展开{kind}正文，长度 {len(text)}；可提高 max_chars 或按原文引用核查。")
    for hit in materials:
        if consume(hit.excerpt):
            kept_materials.append(hit)
        else:
            kept_materials.append(hit.model_copy(update={"excerpt": ""}))
            unresolved.append(f"未展开材料：{hit.title} {hit.ref.locator}，请用 read_source 展开。")
    for item in [*knowledge, *snapshots]:
        refs = item.draft.refs if hasattr(item, "draft") else item.refs
        for ref in refs:
            if not store.read_source(ref).is_current:
                unresolved.append(f"条目 {item.id} 引用了旧来源版本 {ref.revision[:12]}，请核查当前原文。")
    return ContextPacket(project_id=project_id, context_revision=revision, generated_at=now(), knowledge=kept_knowledge, snapshots=kept_snapshots, materials=kept_materials, unresolved=unresolved, omitted=omitted)
