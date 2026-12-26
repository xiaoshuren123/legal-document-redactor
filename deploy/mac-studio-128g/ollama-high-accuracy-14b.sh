#!/usr/bin/env bash
set -euo pipefail
export OLLAMA_HOST=127.0.0.1:11434
export OLLAMA_NUM_PARALLEL=3
export OLLAMA_MAX_LOADED_MODELS=1
ollama serve &
sleep 2
ollama pull qwen3:14b
# Fallback:
# ollama pull qwen2.5:14b
