#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT"
source .venv/bin/activate
export LEGAL_PLATFORM_PROFILE="${LEGAL_PLATFORM_PROFILE:-dual-q8}"
python -m eval_suite.fetch_tab
python -m eval_suite.build_zh_corpus
python -m eval_suite.run_public_benchmark
python -m eval_suite.quantization_decision
echo "Mac eval complete. See eval_suite/output/quantization_decision.md"
