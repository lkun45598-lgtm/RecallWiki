"""Candidate state transitions and a separate, user-operated review surface."""
import html
import json
import secrets
import re
import uuid
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .models import Candidate, CandidateDraft, Model, now
from .store import Store, digest


class ConflictError(ValueError):
    pass


def _candidate(row) -> Candidate:
    return Candidate(id=row["id"], revision=row["revision"], draft=json.loads(row["draft"]), state=row["state"], created_at=row["created_at"], superseded=bool(row["superseded"]))


def list_candidates(store: Store, project_id: str | None = None, state: str = "pending") -> list[Candidate]:
    clauses, params = [], []
    if project_id:
        store.require_project(project_id)
        clauses.append("project_id=?")
        params.append(project_id)
    if state != "history":
        clauses.extend(["state=?", "superseded=0" if state == "approved" else "current=1"])
        params.append(state)
    sql = "SELECT * FROM candidates" + (" WHERE " + " AND ".join(clauses) if clauses else "") + " ORDER BY created_at DESC,id,revision"
    with store.connection() as db:
        return [_candidate(row) for row in db.execute(sql, params)]


def _insert(db, candidate):
    db.execute("INSERT INTO candidates(id,revision,project_id,draft,state,created_at) VALUES(?,?,?,?,?,?)", (candidate.id, candidate.revision, candidate.draft.project_id, candidate.draft.model_dump_json(), candidate.state, candidate.created_at))


def propose(store: Store, draft: CandidateDraft) -> Candidate:
    store.validate_refs(draft.project_id, draft.refs)
    candidate = Candidate(id=uuid.uuid4().hex, revision=uuid.uuid4().hex, draft=draft, state="pending", created_at=now())
    with store.connection(write=True) as db:
        for row in db.execute("SELECT * FROM candidates WHERE project_id=? AND superseded=0 AND (state='approved' OR (current=1 AND state='pending'))", (draft.project_id,)):
            if _candidate(row).draft == draft:
                return _candidate(row)
        _insert(db, candidate)
    return candidate


def revise(store: Store, candidate_id: str, expected_revision: str, draft: CandidateDraft) -> Candidate:
    store.validate_refs(draft.project_id, draft.refs)
    with store.connection(write=True) as db:
        row = db.execute("SELECT * FROM candidates WHERE id=? AND current=1", (candidate_id,)).fetchone()
        if not row or row["revision"] != expected_revision:
            raise ConflictError("内容已更新，请重新打开后审核")
        if row["project_id"] != draft.project_id:
            raise ValueError("不能通过修订将候选移到其他项目")
        old = _candidate(row)
        if old.draft.kind != draft.kind:
            raise ValueError("不能将知识与待办互相转换")
        approved = db.execute("SELECT revision FROM candidates WHERE id=? AND state='approved' ORDER BY rowid DESC LIMIT 1", (candidate_id,)).fetchone()
        if old.state == "approved":
            realized = {(r.candidate_id, r.revision) for r in old.draft.supersedes}
            draft = draft.model_copy(update={"supersedes": [r for r in draft.supersedes if (r.candidate_id, r.revision) not in realized]})
        candidate = Candidate(id=candidate_id, revision=uuid.uuid4().hex, draft=draft, state="pending", created_at=now())
        db.execute("UPDATE candidates SET current=0 WHERE id=?", (candidate_id,))
        _insert(db, candidate)
        if approved:
            db.execute("INSERT INTO candidate_bases VALUES(?,?,?)", (candidate_id, candidate.revision, approved[0]))
        db.execute("INSERT INTO audit(candidate_id,revision,action,actor,at) VALUES(?,?,?,?,?)", (candidate_id, candidate.revision, "revise", "human", now()))
    return candidate


def review(store: Store, candidate_id: str, expected_revision: str, action: Literal["approve", "reject"], actor: str) -> Candidate:
    if action not in {"approve", "reject"}:
        raise ValueError("无效审核动作")
    with store.connection(write=True) as db:
        row = db.execute("SELECT * FROM candidates WHERE id=? AND current=1", (candidate_id,)).fetchone()
        if not row or row["revision"] != expected_revision or row["state"] != "pending":
            raise ConflictError("内容或审核状态已更新，请重新打开后审核")
        candidate = _candidate(row)
        if action == "approve":
            base = db.execute("SELECT base_revision FROM candidate_bases WHERE id=? AND revision=?", (candidate_id, expected_revision)).fetchone()
            if base:
                effective = db.execute("SELECT 1 FROM candidates WHERE id=? AND revision=? AND state='approved' AND superseded=0", (candidate_id, base[0])).fetchone()
                if not effective:
                    raise ConflictError("该修订所基于的结论已被替代，请核对新的有效结论")
            for old in candidate.draft.supersedes:
                target = db.execute("SELECT * FROM candidates WHERE id=? AND revision=?", (old.candidate_id, old.revision)).fetchone()
                if not target or target["project_id"] != candidate.draft.project_id or target["state"] != "approved" or target["superseded"]:
                    raise ConflictError("待替代的结论版本已变化，请重新核对")
                if _candidate(target).draft.kind != candidate.draft.kind:
                    raise ValueError("知识与待办不能互相替代")
            for old in candidate.draft.supersedes:
                db.execute("UPDATE candidates SET superseded=1 WHERE id=? AND revision=?", (old.candidate_id, old.revision))
            db.execute("UPDATE candidates SET superseded=1 WHERE id=? AND revision<>? AND state='approved'", (candidate_id, expected_revision))
        state = "approved" if action == "approve" else "rejected"
        db.execute("UPDATE candidates SET state=? WHERE id=? AND revision=?", (state, candidate_id, expected_revision))
        db.execute("INSERT INTO audit(candidate_id,revision,action,actor,at) VALUES(?,?,?,?,?)", (candidate_id, expected_revision, action, actor, now()))
        return candidate.model_copy(update={"state": state})


class Login(Model):
    token: str


class Decision(Model):
    expected_revision: str
    action: Literal["approve", "reject"]


class Revision(Model):
    expected_revision: str
    draft: CandidateDraft


def create_review_app(store: Store, access_token: str | None = None) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "[::1]"])
    token = access_token or secrets.token_urlsafe(24)
    # The launch code is local to this review process; never returned by MCP.
    app.state.access_token = token
    sessions: dict[str, str] = {}

    def same_origin(request):
        if request.headers.get("origin") != str(request.base_url).rstrip("/"):
            raise HTTPException(403, "请从本机审核页面操作")

    def authenticate(request, write=False):
        sid = request.cookies.get("knowledge_review", "")
        csrf = sessions.get(sid)
        if not csrf:
            raise HTTPException(403, "请先输入审核码")
        if write:
            same_origin(request)
            if not secrets.compare_digest(request.headers.get("x-csrf-token", ""), csrf):
                raise HTTPException(403, "审核会话已过期，请刷新")
        return csrf

    @app.middleware("http")
    async def response_headers(request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Content-Security-Policy"] = "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'"
        return response

    @app.post("/login")
    def login(body: Login, request: Request):
        same_origin(request)
        if not secrets.compare_digest(body.token, token):
            raise HTTPException(403, "审核码不正确")
        sid, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        sessions[sid] = csrf
        from fastapi.responses import JSONResponse
        response = JSONResponse({"csrf": csrf})
        response.set_cookie("knowledge_review", sid, httponly=True, samesite="strict")
        return response

    @app.get("/review", response_class=HTMLResponse)
    def page(request: Request, project: str | None = None, state: str = "pending"):
        try:
            csrf = authenticate(request)
        except HTTPException:
            return HTMLResponse(_login_page())
        if state not in {"pending", "approved", "rejected", "history"}:
            raise HTTPException(400, "无效筛选")
        try:
            candidates = list_candidates(store, project, state)
        except KeyError as exc:
            raise HTTPException(404, str(exc)) from exc
        cards = "".join(_card(store, candidate, state) for candidate in candidates)
        if not cards:
            cards = '<p class="empty">这里暂时没有条目。AI 提交的候选会出现在待确认列表。</p>'
        options = '<option value="">全部项目</option>' + "".join(f'<option value="{html.escape(p.id)}" {"selected" if p.id == project else ""}>{html.escape(p.name)}</option>' for p in store.projects())
        substitutions = {"CARDS": cards, "PROJECTS": options, "CSRF": html.escape(csrf), "STATE": html.escape(state)}
        template = Path(__file__).with_name("templates").joinpath("review.html").read_text(encoding="utf-8")
        return HTMLResponse(re.sub(r"__(CARDS|PROJECTS|CSRF|STATE)__", lambda match: substitutions[match[1]], template))

    def translate(exc):
        if isinstance(exc, ConflictError):
            raise HTTPException(409, str(exc)) from exc
        raise HTTPException(400, str(exc)) from exc

    @app.post("/review/{candidate_id}")
    def decide(candidate_id: str, body: Decision, request: Request):
        authenticate(request, write=True)
        try:
            return review(store, candidate_id, body.expected_revision, body.action, "human")
        except (ValueError, KeyError) as exc:
            translate(exc)

    @app.post("/review/{candidate_id}/revision")
    def revision(candidate_id: str, body: Revision, request: Request):
        authenticate(request, write=True)
        try:
            return revise(store, candidate_id, body.expected_revision, body.draft)
        except (ValueError, KeyError) as exc:
            translate(exc)

    return app


def _card(store, c, state):
    e = html.escape
    evidence = []
    for ref in c.draft.refs:
        doc = store.source_doc(ref)
        evidence.append(f'<h4>{e(doc.title)} · {e(ref.locator)}</h4><p class="meta">{e(doc.uri)}<br>采集于 {e(doc.captured_at)} · 版本 {e(ref.revision[:12])}</p><pre>{e(store.read_source(ref).text)}</pre>')
    payload = e(c.draft.model_dump_json())
    actions = f'<button onclick="decide(this,\'approve\')">确认保存</button><button class="secondary" onclick="decide(this,\'reject\')">拒绝</button><button class="secondary" onclick="edit(this)">修改内容</button>' if c.state == "pending" and state != "history" else ""
    kind = "知识经验" if c.draft.kind == "knowledge" else "待办"
    status = "已被替代" if c.superseded else {"pending": "待确认", "approved": "当前有效", "rejected": "已拒绝"}[c.state]
    todo = f'<p>负责人：{e(c.draft.owner or "未明确")}　期限：{e(c.draft.due_text or "未明确")}</p>' if c.draft.kind == "todo" else ""
    supersedes = ""
    if c.draft.supersedes:
        with store.connection() as db:
            for old in c.draft.supersedes:
                row = db.execute("SELECT * FROM candidates WHERE id=? AND revision=?", (old.candidate_id, old.revision)).fetchone()
                if row:
                    draft = _candidate(row).draft
                    supersedes += f'<details><summary>对照拟替代的结论</summary><p>{e(draft.text)}</p><p>项目：{e(draft.project_id)} · 验证状态：{e(draft.validation)}</p>' + ''.join(f'<pre>{e(store.read_source(ref).text)}</pre>' for ref in draft.refs) + '</details>'
    return f'<article data-id="{c.id}" data-revision="{c.revision}" data-draft="{payload}"><div class="meta">{e(c.draft.project_id)}　{kind}　{status}　{e(c.created_at)}</div><h2>{e(c.draft.text)}</h2>{todo}{supersedes}<p class="meta">确认只表示采用；验证状态：{"原文支持" if c.draft.validation == "source_supported" else "尚未验证"}</p><details><summary>查看依据与来源</summary>{"".join(evidence)}</details><div class="actions">{actions}</div></article>'


def _login_page():
    return '''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>知识审核</title><style>body{font:17px "Microsoft YaHei",sans-serif;background:#f5f7fa;color:#17283f;max-width:480px;margin:12vh auto;padding:24px}input,button{font:inherit;padding:12px;margin:8px 0;box-sizing:border-box;width:100%}button{background:#245b99;color:white;border:0}p{line-height:1.7}</style><h1>知识审核</h1><p>输入启动时生成的本机审核码。候选只有经过你的确认，才会成为长期知识。</p><form id="login"><input type="password" name="code" autocomplete="off" aria-label="审核码" required><button>进入审核</button></form><p id="message" role="alert"></p><script>document.querySelector('form').onsubmit=async e=>{e.preventDefault();const r=await fetch('/login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({token:e.target.code.value})});if(r.ok)location.href='/review';else document.querySelector('#message').textContent='审核码不正确，请核对启动时的文件。'};</script></html>'''
