import os
import sqlite3
from contextlib import closing
from pathlib import Path

from .models import CandidateDraft, Snapshot


def backup_database(source: Path, destination: Path) -> None:
    source, destination = Path(source).resolve(strict=True), Path(destination).resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(destination, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(fd)
    try:
        with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as src, closing(sqlite3.connect(destination)) as dst:
            src.backup(dst)
    except BaseException:
        destination.unlink(missing_ok=True)  # Only the new, exclusively-created backup.
        raise


def verify_backup(path: Path) -> dict[str, object]:
    path = Path(path).resolve(strict=True)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        integrity = db.execute("PRAGMA integrity_check").fetchone()[0]
        foreign = db.execute("PRAGMA foreign_key_check").fetchall()
        versions = {(row[0], row[1]): row[2] for row in db.execute("SELECT source_id,revision,doc FROM source_versions")}
        import json
        docs = {key: json.loads(value) for key, value in versions.items()}
        for source_id, project_id, revision in db.execute("SELECT id,project_id,current_revision FROM sources"):
            if (source_id, revision) not in docs or docs[(source_id, revision)]["project_id"] != project_id:
                raise ValueError("备份的当前来源指针或项目归属无效")
        refs = []
        for row in db.execute("SELECT draft FROM candidates"):
            draft = CandidateDraft.model_validate_json(row[0])
            refs.extend((draft.project_id, ref) for ref in draft.refs)
            for old in draft.supersedes:
                target = db.execute("SELECT project_id FROM candidates WHERE id=? AND revision=?", (old.candidate_id, old.revision)).fetchone()
                if not target or target[0] != draft.project_id:
                    raise ValueError("备份的知识替代关系无效")
        for row in db.execute("SELECT data FROM snapshots"):
            snapshot = Snapshot.model_validate_json(row[0])
            refs.extend((snapshot.project_id, ref) for ref in snapshot.refs)
        for project_id, ref in refs:
            doc = docs.get((ref.source_id, ref.revision))
            if not doc or doc["project_id"] != project_id or (ref.locator != "document" and not any(b["locator"] == ref.locator for b in doc["blocks"])):
                raise ValueError("备份存在失效原文引用")
        counts = {table: db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] for table in ("projects", "sources", "source_versions", "snapshots", "candidates", "audit")}
        if integrity != "ok" or foreign:
            raise ValueError("备份完整性检查未通过")
        return {"integrity": integrity, "counts": counts, "references_checked": len(refs)}
