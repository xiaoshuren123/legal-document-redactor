#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT"
set -a
source "$ROOT/deploy/mac-studio-128g/balanced-8b.env"
set +a
export PYTHONPATH="$ROOT"
# Ollama / llama.cpp Metal / MLX must already be listening on localhost.
exec "$ROOT/.venv/bin/python" -m src.cli serve --host 0.0.0.0 --port 8765
