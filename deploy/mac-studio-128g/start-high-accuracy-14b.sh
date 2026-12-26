#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT"
set -a
source "$ROOT/deploy/mac-studio-128g/high-accuracy-14b.env"
set +a
export PYTHONPATH="$ROOT"
exec "$ROOT/.venv/bin/python" -m src.cli serve --host 0.0.0.0 --port 8765
