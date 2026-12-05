#!/usr/bin/env bash
set -euo pipefail
knowledge_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
exec "$knowledge_root/.venv/bin/python" -m personal_knowledge "${1:-review}" --db "$knowledge_root/data/knowledge.sqlite3"
