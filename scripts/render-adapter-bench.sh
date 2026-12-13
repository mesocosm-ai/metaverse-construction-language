#!/usr/bin/env bash
# Renderer adapter benchmark (T3).
#
#   scripts/render-adapter-bench.sh [output.json]
#
# Runs the kanban fixture through the DOM adapter and the Canvas prototype
# (recording surface, jsdom) and writes one dated JSON evidence file.
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
OUT=${1:-"$ROOT/sdk/bench/results/render-adapter-$(date +%Y%m%d).json"}

cd "$ROOT/browser"
node --require ts-node/register/transpile-only bench/render-adapter-bench.ts > "$OUT"
echo "wrote ${OUT#"$ROOT"/}"
