#!/usr/bin/env bash
set -euo pipefail
# MLX OpenAI-compatible server on localhost. Shared by llm:instruct-shared.
python -m mlx_lm.server --model mlx-community/Qwen3-8B-4bit --host 127.0.0.1 --port 8080
