"""Runtime V2 kanban proof of concept.

Runs the same kanban business sources and the same isolated seed data in two
runtime modes and prints/records an evidence report:

    python sdk/bench/kanban_poc.py --mode strict
    python sdk/bench/kanban_poc.py --mode legacy
    python sdk/bench/kanban_poc.py --compare

The source Space defaults to ``~/mcl-spaces/sample-board`` and can be changed
with ``--source`` or ``MCL_POC_SPACE``.  ``data.json`` is never copied: the
Space's own ``bootstrap`` writes the deterministic seed into the copied Space.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import threading
from datetime import datetime
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import kanban_harness  # noqa: E402

RESULTS_DIR = Path(__file__).resolve().parent / "results"


def _run(source: Path, root: Path, mode: str) -> dict:
    return kanban_harness.run_mode(source, root, runtime=mode)


def _compare(strict: dict, legacy: dict) -> dict:
    steps = {}
    for name in ("init", "open_task_detail", "advance_task", "reload_init"):
        strict_step = strict["steps"][name]
        legacy_step = legacy["steps"][name]
        steps[name] = {
            "methodReturnData_equal": strict_step["methodReturnData"] == legacy_step["methodReturnData"],
            "clientActionList_equal": strict_step["clientActionList"] == legacy_step["clientActionList"],
            "execution_mode": {
                "strict": (strict_step.get("invocation") or {}).get("execution_mode"),
                "legacy": (legacy_step.get("invocation") or {}).get("execution_mode", "legacy (no metadata)"),
            },
            "state_patch_keys": {
                "strict": sorted(strict_step["statePatch"].keys()),
                "legacy": sorted(legacy_step["statePatch"].keys()),
            },
        }
    columns = {
        mode: {
            "keys": [column.get("key") for column in run["final_state"].get("columns") or []],
            "task_ids": {
                column.get("key"): [item.get("id") for item in column.get("tasks") or []]
                for column in run["final_state"].get("columns") or []
            },
        }
        for mode, run in (("strict", strict), ("legacy", legacy))
    }
    return {
        "task": {"strict": strict["task"], "legacy": legacy["task"]},
        "after_reload": {"strict": strict["after_reload"], "legacy": legacy["after_reload"]},
        "conflict": {"strict": strict["conflict"], "legacy": legacy["conflict"]},
        "steps": steps,
        "board_equal": kanban_harness.normalize(columns["strict"]) == kanban_harness.normalize(columns["legacy"]),
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Runtime V2 kanban end-to-end PoC")
    parser.add_argument("--source", default=os.getenv("MCL_POC_SPACE", str(kanban_harness.DEFAULT_SOURCE_SPACE)))
    parser.add_argument("--mode", choices=["strict", "compat", "legacy"], default="strict")
    parser.add_argument("--compare", action="store_true", help="run strict and legacy and diff the results")
    parser.add_argument("--out", default="", help="write the JSON report to this path")
    parser.add_argument("--serve", action="store_true", help="serve the PoC Space instead of running the chain (for the jsdom click PoC)")
    parser.add_argument("--port", type=int, default=0, help="port for --serve (0 picks a free one)")
    parser.add_argument("--spaces-root", default="", help="spaces root for --serve (defaults to a temp directory)")
    args = parser.parse_args(argv)

    source = Path(args.source).expanduser().resolve()
    if not (source / "main.mcs").is_file():
        print(f"source Space not found: {source}", file=sys.stderr)
        return 2

    if args.serve:
        return _serve(source, args)

    report = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "source_space": str(source),
        "python": sys.version.split()[0],
    }
    with tempfile.TemporaryDirectory(prefix="mcl-poc-") as workspace:
        root = Path(workspace)
        modes = ["strict", "legacy"] if args.compare else [args.mode]
        runs = {}
        for index, mode in enumerate(modes):
            spaces_root = root / f"{mode}-{index}"
            spaces_root.mkdir()
            runs[mode] = _run(source, spaces_root, mode)
        report["runs"] = {
            mode: {
                "runtime": run["runtime"],
                "task": run["task"],
                "after_reload": run["after_reload"],
                "conflict": run["conflict"],
                "steps": run["steps"],
            }
            for mode, run in runs.items()
        }
        if args.compare:
            report["comparison"] = _compare(runs["strict"], runs["legacy"])

    print(json.dumps(report, ensure_ascii=False, indent=2))
    if args.out:
        output = Path(args.out).expanduser()
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\nreport written to {output}", file=sys.stderr)
    return 0


def _serve(source: Path, args) -> int:
    from mcl_sdk.server.http import ReferenceHost, make_handler

    root = Path(args.spaces_root).expanduser() if args.spaces_root else Path(tempfile.mkdtemp(prefix="mcl-poc-serve-"))
    root.mkdir(parents=True, exist_ok=True)
    kanban_harness.prepare_space(source, root, runtime=args.mode, name="kanban-poc")
    backend = ReferenceHost(str(root))
    server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(backend))
    print(f"serving {root} at http://127.0.0.1:{server.server_port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.shutdown()
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
