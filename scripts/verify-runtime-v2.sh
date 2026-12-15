#!/usr/bin/env bash
# Runtime V2 verification gate.
#
#   scripts/verify-runtime-v2.sh            # tests + audit + PoC
#   scripts/verify-runtime-v2.sh --with-bench
#
# Requires the repo-root virtualenv (`.venv`) for the Python side and
# `browser/node_modules` for the renderer tests.
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
PYTHON=${MCL_PYTHON:-"$ROOT/.venv/bin/python"}
WITH_BENCH=0
WITH_RENDER_BENCH=0
for arg in "$@"; do
  case "$arg" in
    --with-bench) WITH_BENCH=1 ;;
    --with-render-bench) WITH_RENDER_BENCH=1 ;;
    *) echo "usage: $0 [--with-bench] [--with-render-bench]" >&2; exit 2 ;;
  esac
done

cd "$ROOT"

echo "== component contract generation check"
"$PYTHON" scripts/generate-component-contract.py --check

echo "== renderer capability matrix check"
"$PYTHON" scripts/generate-renderer-capability.py --check

echo "== examples"
"$PYTHON" scripts/verify_examples.py

echo "== SDK tests"
"$PYTHON" -m pytest sdk -q

echo "== golden cases"
"$PYTHON" sdk/tests/run_golden_cases.py

echo "== browser renderer tests"
(cd browser && npm test)

echo "== structured-runtime capability audit"
PYTHONPATH="$ROOT/sdk/src" "$PYTHON" sdk/bench/capability_audit.py --spaces-root "${MCL_SPACES_ROOT:-$ROOT/examples}" --out sdk/bench/results/capability-audit.json >/dev/null
echo "   wrote sdk/bench/results/capability-audit.json"
PYTHONPATH="$ROOT/sdk/src" "$PYTHON" sdk/bench/capability_audit.py --spaces-root "${MCL_SPACES_ROOT:-$ROOT/examples}" --compat-imports --out sdk/bench/results/capability-audit-lowering.json >/dev/null
echo "   wrote sdk/bench/results/capability-audit-lowering.json"

echo "== component contract audit"
PYTHONPATH="$ROOT/sdk/src" "$PYTHON" sdk/bench/component_audit.py --spaces-root "${MCL_SPACES_ROOT:-$ROOT/examples}" --out sdk/bench/results/component-audit.json >/dev/null
echo "   wrote sdk/bench/results/component-audit.json"

echo "== differential audit (strict vs legacy)"
PYTHONPATH="$ROOT/sdk/src" "$PYTHON" sdk/bench/differential_audit.py --spaces-root "${MCL_SPACES_ROOT:-$ROOT/examples}" --out sdk/bench/results/differential.json >/dev/null
echo "   wrote sdk/bench/results/differential.json"

if [ -n "${MCL_POC_SPACE:-}" ] && [ -f "$MCL_POC_SPACE/main.mcs" ]; then
  echo "== kanban PoC (strict vs legacy)"
  "$PYTHON" sdk/bench/kanban_poc.py --compare --out sdk/bench/results/kanban-poc.json >/dev/null
  echo "   wrote sdk/bench/results/kanban-poc.json"
else
  echo "== kanban PoC skipped (set MCL_POC_SPACE to a kanban Space)"
fi

if [ "$WITH_RENDER_BENCH" = "1" ]; then
  echo "== renderer adapter benchmark (DOM vs Canvas)"
  (cd browser && npm run bench:adapter)
fi

if [ "$WITH_BENCH" = "1" ]; then
  echo "== runtime baseline"
  MCL_PROFILE=1 "$PYTHON" sdk/bench/runtime_bench.py --iterations 10 --engines tree,compiled,legacy
fi

echo "OK"
