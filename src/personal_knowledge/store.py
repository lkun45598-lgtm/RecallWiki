import hashlib
import json
import sqlite3
from datetime import datetime
from contextlib import contextmanager
from pathlib import Path

from .models import Candidate, Project, Snapshot, SourceBlock, SourceDoc, SourceRef


def digest(value) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


class Store:
    def __init__(self, db_path: Path):
        self.db_path = Path(db_path).resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(Path(__file__).with_name("schema.sql").read_text(encoding="utf-8"))

    @contextmanager
    def connection(self, write=False):
        db = sqlite3.connect(self.db_path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            if write:
                db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def register_project(self, project: Project):
        with self.connection(write=True) as db:
            db.execute("INSERT INTO projects VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET name=excluded.name,aliases=excluded.aliases", (project.id, project.name, json.dumps(project.aliases, ensure_ascii=False)))

    def projects(self):
        with self.connection() as db:
            return [Project(id=row["id"], name=row["name"], aliases=json.loads(row["aliases"])) for row in db.execute("SELECT * FROM projects ORDER BY id")]

    def require_project(self, project_id):
        matches = [p for p in self.projects() if p.id == project_id]
        if not matches:
            raise KeyError(f"未登记项目：{project_id}")
        return matches[0]

    def ingest_source(self, doc: SourceDoc) -> SourceRef:
        source_id = digest([doc.kind, doc.uri])
        revision = digest([doc.project_id, doc.title, [b.model_dump() for b in doc.blocks]])
        with self.connection(write=True) as db:
            old = db.execute("SELECT project_id,current_revision,updated_at FROM sources WHERE id=?", (source_id,)).fetchone()
            if old and old[0] != doc.project_id:
                raise ValueError("同一来源不能悄悄转移到另一个项目")
            replay = db.execute("SELECT 1 FROM source_versions WHERE source_id=? AND revision=?", (source_id, revision)).fetchone()
            if not old or datetime.fromisoformat(doc.captured_at) > datetime.fromisoformat(old["updated_at"]) or (doc.captured_at == old["updated_at"] and not replay):
                db.execute("INSERT INTO sources VALUES(?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET current_revision=excluded.current_revision,updated_at=excluded.updated_at", (source_id, doc.project_id, doc.kind, doc.uri, revision, doc.captured_at))
            db.execute("INSERT OR IGNORE INTO source_versions VALUES(?,?,?)", (source_id, revision, doc.model_dump_json()))
        return SourceRef(source_id=source_id, revision=revision)

    def source_versions(self, source_id):
        with self.connection() as db:
            return [r[0] for r in db.execute("SELECT revision FROM source_versions WHERE source_id=? ORDER BY rowid", (source_id,))]

    def source_doc(self, ref: SourceRef) -> SourceDoc:
        with self.connection() as db:
            row = db.execute("SELECT doc FROM source_versions WHERE source_id=? AND revision=?", (ref.source_id, ref.revision)).fetchone()
        if row is None:
            raise KeyError("来源或版本不存在")
        return SourceDoc.model_validate_json(row[0])

    def read_source(self, ref: SourceRef) -> SourceBlock:
        doc = self.source_doc(ref)
        with self.connection() as db:
            current = db.execute("SELECT current_revision,updated_at FROM sources WHERE id=?", (ref.source_id,)).fetchone()
        meta = dict(uri=doc.uri, title=doc.title, captured_at=doc.captured_at, last_synced_at=current["updated_at"], is_current=current["current_revision"] == ref.revision)
        if ref.locator == "document":
            return SourceBlock(locator="document", text="\n".join(b.text for b in doc.blocks), **meta)
        for block in doc.blocks:
            if block.locator == ref.locator:
                return block.model_copy(update=meta)
        raise KeyError(f"正文定位不存在：{ref.locator}")

    def validate_refs(self, project_id, refs):
        self.require_project(project_id)
        for ref in refs:
            if self.source_doc(ref).project_id != project_id:
                raise ValueError("引用不属于本项目")
            self.read_source(ref)

    def current_sources(self, project_id):
        self.require_project(project_id)
        with self.connection() as db:
            rows = db.execute("SELECT s.id,s.current_revision,v.doc FROM sources s JOIN source_versions v ON v.source_id=s.id AND v.revision=s.current_revision WHERE s.project_id=? ORDER BY s.id", (project_id,)).fetchall()
        return [(SourceRef(source_id=r[0], revision=r[1]), SourceDoc.model_validate_json(r[2])) for r in rows]

    def save_snapshot(self, snapshot: Snapshot) -> Snapshot:
        snapshot = snapshot.model_copy(update={"id": digest([snapshot.project_id, snapshot.author, snapshot.text, [r.model_dump() for r in snapshot.refs], snapshot.captured_at])})
        with self.connection(write=True) as db:
            db.execute("INSERT INTO snapshots(project_id,author,data) VALUES(?,?,?)", (snapshot.project_id, snapshot.author, snapshot.model_dump_json()))
        return snapshot

    def latest_snapshots(self, project_id: str) -> list[Snapshot]:
        self.require_project(project_id)
        with self.connection() as db:
            rows = db.execute("SELECT data FROM snapshots WHERE project_id=? ORDER BY id DESC", (project_id,)).fetchall()
        seen = set()
        result = []
        for row in rows:
            snapshot = Snapshot.model_validate_json(row[0])
            if snapshot.author not in seen:
                seen.add(snapshot.author)
                result.append(snapshot)
        return list(reversed(result))

    def current_approved_knowledge(self, project_id: str) -> list[Candidate]:
        self.require_project(project_id)
        with self.connection() as db:
            rows = db.execute("SELECT draft,revision,state,created_at,id FROM candidates WHERE project_id=? AND state='approved' AND superseded=0 ORDER BY created_at", (project_id,)).fetchall()
        return [c for row in rows if (c := Candidate(id=row["id"], revision=row["revision"], draft=json.loads(row["draft"]), state=row["state"], created_at=row["created_at"])).draft.kind == "knowledge"]
