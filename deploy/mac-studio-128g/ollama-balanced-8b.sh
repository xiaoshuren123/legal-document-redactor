#!/usr/bin/env bash
set -euo pipefail
# Bind Ollama to localhost only. Colleagues never talk to the model port.
export OLLAMA_HOST=127.0.0.1:11434
export OLLAMA_NUM_PARALLEL=4
export OLLAMA_MAX_LOADED_MODELS=1
ollama serve &
sleep 2
ollama pull qwen3:8b
# Fallback if Qwen3 is unavailable:
# ollama pull qwen2.5:7b
