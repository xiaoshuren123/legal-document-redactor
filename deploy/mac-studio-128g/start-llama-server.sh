#!/usr/bin/env bash
set -euo pipefail
SLOT="${1:-zh-core}"
ROOT="${LEGAL_PLATFORM_ROOT:-/opt/legal-platform}"
PROFILE="${LEGAL_PLATFORM_MEMORY_PROFILE:-dual-q8}"
QUANT="q8_0"
if [[ "$PROFILE" == "dual-bf16" ]]; then
  QUANT="bf16"
fi

if [[ "$SLOT" == "zh-core" ]]; then
  MODEL="${LEGAL_LLM_ZH_GGUF:-$ROOT/models/qwen3.5-9b-${QUANT}.gguf}"
  PORT=8081
  ALIAS="qwen3.5-9b"
  CTX="${LEGAL_LLM_ZH_CTX:-8192}"
  PARALLEL="${LEGAL_LLM_ZH_PARALLEL:-4}"
elif [[ "$SLOT" == "en-translate" ]]; then
  MODEL="${LEGAL_LLM_EN_GGUF:-$ROOT/models/gemma-4-12b-${QUANT}.gguf}"
  PORT=8082
  ALIAS="gemma-4-12b"
  CTX="${LEGAL_LLM_EN_CTX:-8192}"
  PARALLEL="${LEGAL_LLM_EN_PARALLEL:-3}"
else
  echo "unknown slot: $SLOT" >&2
  exit 1
fi

# Resident llama.cpp server: localhost only, Metal, continuous batching, Prometheus metrics.
exec llama-server \
  -m "$MODEL" \
  --alias "$ALIAS" \
  --host 127.0.0.1 \
  --port "$PORT" \
  -ngl 99 \
  -c "$CTX" \
  -np "$PARALLEL" \
  --cont-batching \
  --metrics \
  --jinja
