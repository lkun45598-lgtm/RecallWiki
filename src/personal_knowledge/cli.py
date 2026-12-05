import argparse
import json
import sys
from pathlib import Path

from .models import Project
from .store import Store


def output(value):
    if hasattr(value, "model_dump"):
        value = value.model_dump()
    print(json.dumps(value, ensure_ascii=False, indent=2, default=str))


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="个人共享上下文")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("init", "import", "context", "mcp", "review", "backup", "verify-backup"):
        child = sub.add_parser(name)
        child.add_argument("--db", type=Path, default=Path("data/knowledge.sqlite3"))
        if name == "import":
            child.add_argument("--project", required=True)
            child.add_argument("path", type=Path)
        if name == "context":
            child.add_argument("--project", required=True)
            child.add_argument("--task", default="")
        if name == "review":
            child.add_argument("--host", default="127.0.0.1", choices=["127.0.0.1", "::1"])
            child.add_argument("--port", type=int, default=8765)
        if name == "backup":
            child.add_argument("--output", type=Path, required=True)
    project = sub.add_parser("project").add_subparsers(dest="project_command", required=True).add_parser("add")
    project.add_argument("--db", type=Path, default=Path("data/knowledge.sqlite3"))
    project.add_argument("--id", required=True)
    project.add_argument("--name", required=True)
    project.add_argument("--alias", action="append", default=[])
    args = parser.parse_args()
    try:
        if args.command in {"backup", "verify-backup"}:
            from .backup import backup_database, verify_backup
            if args.command == "backup":
                backup_database(args.db, args.output)
                output({"backup": str(args.output.resolve())})
            else:
                output(verify_backup(args.db))
            return
        store = Store(args.db)
        if args.command == "init":
            output({"database": str(store.db_path), "ready": True})
        elif args.command == "project":
            p = Project(id=args.id, name=args.name, aliases=args.alias)
            store.register_project(p)
            output(p)
        elif args.command == "import":
            from .imports import parse_path
            output(store.ingest_source(parse_path(args.path, args.project)))
        elif args.command == "context":
            from .context import get_context
            output(get_context(store, args.project, args.task))
        elif args.command == "mcp":
            from .mcp_server import serve_stdio
            serve_stdio(store)
        elif args.command == "review":
            import os
            import socket
            import uvicorn
            from .review import create_review_app
            with socket.socket(socket.AF_INET6 if args.host == "::1" else socket.AF_INET) as listener:
                listener.bind((args.host, args.port))
                listener.listen(128)
                app = create_review_app(store)
                access_file = store.db_path.parent / "review-access.txt"
                fd = os.open(access_file, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    handle.write(app.state.access_token)
                os.chmod(access_file, 0o600)
                print(f"审核码保存在本机文件：{access_file}。请本人输入，不要把审核码发给 AI。", file=sys.stderr)
                uvicorn.Server(uvicorn.Config(app, host=args.host, port=args.port)).run(sockets=[listener])
    except (ValueError, KeyError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(2)


if __name__ == "__main__":
    main()
