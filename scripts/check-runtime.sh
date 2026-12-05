#!/usr/bin/env bash
set -euo pipefail
knowledge_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
"$knowledge_root/.venv/bin/python" --version
df -h "$knowledge_root"
