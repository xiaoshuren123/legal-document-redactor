#!/usr/bin/env bash
set -euo pipefail
MODEL="${1:-/opt/legal-platform/models/qwen3-8b-instruct-q4_k_m.gguf}"
# Metal acceleration, localhost only.
llama-server -m "$MODEL" --host 127.0.0.1 --port 8080 -ngl 99 -c 8192 -np 4
