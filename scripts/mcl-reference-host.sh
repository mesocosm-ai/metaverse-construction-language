#!/usr/bin/env bash
# Start / stop the standalone MCL reference host used by the host right sidebar.
#
# `start` launches the host in its own session (setsid), so it keeps running
# after the host client exits or restarts. The default spaces root is
# ~/mcl-spaces, the same catalog the sidebar shows.
#
#   scripts/mcl-reference-host.sh start
#   scripts/mcl-reference-host.sh stop
#   scripts/mcl-reference-host.sh status
#   scripts/mcl-reference-host.sh restart
#
# Environment:
#   MCL_PYTHON       Python with the mcl_sdk package (default: <repo>/.venv/bin/python)
#   MCL_SPACES_ROOT  directory whose child directories are Spaces (default: ~/mcl-spaces)
#   MCL_HOST         bind host (default: 127.0.0.1)
#   MCL_PORT         port (default: 8765)
#   MCL_STATE_DIR    pid/log directory (default: ~/.host/mcl-space)
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
PYTHON=${MCL_PYTHON:-"$ROOT/.venv/bin/python"}
SPACES_ROOT=${MCL_SPACES_ROOT:-"$HOME/mcl-spaces"}
HOST=${MCL_HOST:-127.0.0.1}
PORT=${MCL_PORT:-8765}
STATE_DIR=${MCL_STATE_DIR:-"$HOME/.host/mcl-space"}
LOG=${MCL_HOST_LOG:-"$STATE_DIR/host.log"}
PID=${MCL_HOST_PID:-"$STATE_DIR/host.pid"}
URL="http://$HOST:$PORT"

alive() {
  [ -f "$PID" ] || return 1
  local pid
  pid=$(cat "$PID")
  kill -0 "$pid" 2>/dev/null || return 1
  # Guard against a stale pid file whose number was reused by another process.
  ps -p "$pid" -o command= 2>/dev/null | grep -q "mcl_sdk.server"
}

healthy() {
  curl -fsS --max-time 1 "$URL/api/space/spaces" >/dev/null 2>&1
}

status() {
  if alive; then
    echo "running (pid $(cat "$PID")) at $URL"
    return 0
  fi
  if healthy; then
    echo "running (external pid) at $URL"
    return 0
  fi
  echo "stopped"
  return 1
}

start() {
  if healthy; then
    status
    return 0
  fi
  if [ ! -x "$PYTHON" ]; then
    echo "MCL_PYTHON is not executable: $PYTHON" >&2
    return 1
  fi
  if [ ! -d "$SPACES_ROOT" ]; then
    echo "MCL_SPACES_ROOT does not exist: $SPACES_ROOT" >&2
    return 1
  fi
  mkdir -p "$STATE_DIR"
  "$PYTHON" - "$PYTHON" "$ROOT" "$SPACES_ROOT" "$HOST" "$PORT" "$LOG" "$PID" <<'PY'
import os
import subprocess
import sys

python, root, spaces, host, port, log, pid = sys.argv[1:]
env = dict(os.environ)
source = os.path.join(root, "sdk", "src")
env["PYTHONPATH"] = source + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
with open(log, "ab") as out:
    process = subprocess.Popen(
        [python, "-m", "mcl_sdk.server", "--spaces-root", spaces, "--host", host, "--port", port],
        cwd=root,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=out,
        stderr=subprocess.STDOUT,
        start_new_session=True,
        close_fds=True,
    )
with open(pid, "w", encoding="utf-8") as handle:
    handle.write(f"{process.pid}\n")
PY
  for _ in $(seq 1 25); do
    if healthy; then
      status
      return 0
    fi
    sleep 0.2
  done
  echo "failed to start the reference host; see $LOG" >&2
  tail -20 "$LOG" >&2 || true
  return 1
}

stop() {
  if ! alive; then
    if healthy; then
      echo "an external process is serving $URL; refusing to kill it" >&2
      return 1
    fi
    rm -f "$PID"
    echo "not running"
    return 0
  fi
  kill "$(cat "$PID")" 2>/dev/null || true
  for _ in $(seq 1 25); do
    if ! alive; then
      rm -f "$PID"
      echo "stopped"
      return 0
    fi
    sleep 0.2
  done
  kill -9 "$(cat "$PID")" 2>/dev/null || true
  rm -f "$PID"
  echo "stopped"
}

case "${1:-start}" in
  start) start ;;
  stop) stop ;;
  status) status ;;
  restart) stop; start ;;
  *)
    echo "usage: $0 {start|stop|status|restart}" >&2
    exit 2
    ;;
esac
