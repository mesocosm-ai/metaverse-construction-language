#!/usr/bin/env bash
# Render a real compiled Space page through the browser package.
#
# Starts the reference host on a committed example Space, renders its compiled
# page in jsdom, clicks the page's button, and asserts the round trip through the
# host's invoke endpoint. This is the only check that exercises the renderer
# against IR the SDK actually emits; the unit suite feeds hand-written IR.
#
#   scripts/run_page_smoke.sh                 # the default `examples/hello` Space
#   MCL_SMOKE_SPACE=board scripts/run_page_smoke.sh
#
# Needs Python 3.11+ and a built `browser/node_modules` (`npm ci`).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SPACE="${MCL_SMOKE_SPACE:-hello}"
ROUTE="${MCL_SMOKE_ROUTE:-/}"
PYTHON="${MCL_SMOKE_PYTHON:-python3}"

if ! command -v "$PYTHON" >/dev/null 2>&1; then
  echo "no Python interpreter on PATH (tried '$PYTHON'); set MCL_SMOKE_PYTHON" >&2
  exit 1
fi
if [ ! -d "$ROOT/browser/node_modules" ]; then
  echo "browser/node_modules is missing; run 'npm ci' in browser/ first" >&2
  exit 1
fi
if [ ! -d "$ROOT/examples/$SPACE" ]; then
  echo "no such example Space: examples/$SPACE" >&2
  exit 1
fi

WORK="$(mktemp -d)"
HOST_PID=""
cleanup() {
  if [ -n "$HOST_PID" ]; then
    kill "$HOST_PID" 2>/dev/null || true
    wait "$HOST_PID" 2>/dev/null || true
  fi
  rm -rf "$WORK"
}
trap cleanup EXIT

# The host writes data.json beside each Space; run on a copy so the checkout
# stays clean and repeat runs start from the same state.
mkdir -p "$WORK/spaces"
cp -r "$ROOT/examples/$SPACE" "$WORK/spaces/$SPACE"

LOG="$WORK/host.log"
PYTHONPATH="$ROOT/sdk/src" "$PYTHON" -m mcl_sdk.server \
  --spaces-root "$WORK/spaces" --port 0 >"$LOG" 2>&1 &
HOST_PID=$!

# The host prints the port it actually bound, so :0 never races another process.
BASE_URL=""
for _ in $(seq 1 100); do
  if ! kill -0 "$HOST_PID" 2>/dev/null; then
    echo "the reference host exited during startup:" >&2
    cat "$LOG" >&2
    exit 1
  fi
  BASE_URL="$(sed -n 's/.*listening on http:\/\/\([0-9.]*:[0-9]*\).*/\1/p' "$LOG" | head -1)"
  if [ -n "$BASE_URL" ] && curl -sf "http://$BASE_URL/health" >/dev/null 2>&1; then
    BASE_URL="http://$BASE_URL"
    break
  fi
  BASE_URL=""
  sleep 0.1
done

if [ -z "$BASE_URL" ]; then
  echo "the reference host did not become healthy within 10s:" >&2
  cat "$LOG" >&2
  exit 1
fi

echo "smoke: $SPACE at $BASE_URL (route $ROUTE)"
cd "$ROOT/browser"
MCL_SMOKE_BASE_URL="$BASE_URL" \
MCL_SMOKE_SPACE_ID="$SPACE" \
MCL_SMOKE_ROUTE="$ROUTE" \
  node --require ts-node/register/transpile-only --test test/smokePage.test.ts
