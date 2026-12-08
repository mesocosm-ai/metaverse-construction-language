"""Runtime V2 latency/size baseline.

Runs the kanban chain on two identical isolated copies of a Space — one in
``legacy`` mode (pre-v2: flat dispatch + ``exec`` + full-state patches) and one
in ``strict`` mode (isolated contract + structured interpreter + diff patches) —
and reports per-step p50/p95, payload sizes and where the time went.

The report deliberately separates the interpreter from persistence: the
Space's own ``_snapshot_all()`` and the host's whole-document ``data.json`` write
are measured independently, so a hot snapshot is never credited to (or blamed
on) the new executor.

    MCL_PROFILE=1 python sdk/bench/runtime_bench.py --iterations 20
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

sys.path.insert(0, str(Path(__file__).resolve().parent))

import kanban_harness  # noqa: E402

RESULTS_DIR = Path(__file__).resolve().parent / "results"
STEPS = ("init", "open_task_detail", "advance_next", "advance_prev", "reload")


def _percentile(values: List[float], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int(round((len(ordered) - 1) * fraction))))
    return ordered[index]


def _summary(values: List[float]) -> Dict[str, float]:
    if not values:
        return {"count": 0, "mean": 0.0, "p50": 0.0, "p95": 0.0, "max": 0.0}
    return {
        "count": len(values),
        "mean": round(statistics.fmean(values), 3),
        "p50": round(_percentile(values, 0.5), 3),
        "p95": round(_percentile(values, 0.95), 3),
        "max": round(max(values), 3),
    }


def _measure_chain(server: kanban_harness.ReferenceServer, space_id: str, iterations: int) -> Dict[str, Any]:
    chain = kanban_harness.KanbanChain(server, space_id)
    chain.load()
    chain._invoke("init")
    task = chain.pick_task()

    latency: Dict[str, List[float]] = {step: [] for step in STEPS}
    run_ms: Dict[str, List[float]] = {step: [] for step in STEPS}
    persist_ms: Dict[str, List[float]] = {step: [] for step in STEPS}
    payload_bytes: Dict[str, List[float]] = {step: [] for step in STEPS}
    totals: List[float] = []
    runs: List[float] = []
    persists: List[float] = []
    structured_calls = 0
    legacy_calls = 0

    def timed(step: str, method: str, args: Dict[str, Any] = None) -> Dict[str, Any]:
        started = time.perf_counter()
        if step == "reload":
            chain.load()
            response = chain._invoke("init")
        else:
            response = chain._invoke(method, args or {})
        elapsed = (time.perf_counter() - started) * 1000.0
        latency[step].append(elapsed)
        totals.append(elapsed)
        timings = response.get("timings") or {}
        if timings.get("invoke_ms") is not None:
            runs.append(float(timings["invoke_ms"]))
            run_ms[step].append(float(timings["invoke_ms"]))
        if timings.get("method_run_ms") is not None:
            persist_ms[step].append(float(timings.get("method_run_ms") or 0.0))
            persists.append(float(timings.get("persist_ms") or 0.0))
        invocation = response.get("invocation") or {}
        if invocation.get("execution_mode") == "structured":
            nonlocal structured_calls
            structured_calls += 1
        elif invocation.get("execution_mode") == "legacy":
            nonlocal legacy_calls
            legacy_calls += 1
        size = len(json.dumps(response, ensure_ascii=False, default=str).encode("utf-8"))
        payload_bytes[step].append(size)
        return response

    # Warm-up (compile caches, page artifacts, seed).
    timed("init", "init")
    timed("open_task_detail", "open_task_detail", {"task_id": task["id"]})

    for _ in range(max(1, iterations)):
        timed("init", "init")
        timed("open_task_detail", "open_task_detail", {"task_id": task["id"]})
        timed("advance_next", "advance_task", {"task_id": task["id"], "status": task["next_status"]})
        timed("advance_prev", "advance_task", {"task_id": task["id"], "status": task["prev_status"]})
        timed("reload", "init")

    return {
        "steps": {
            step: {
                "latency_ms": _summary(latency[step]),
                "payload_bytes": _summary(payload_bytes[step]),
                "run_ms": _summary(run_ms[step]),
            }
            for step in STEPS
        },
        "overall": _summary(totals),
        "run_ms": _summary(runs),
        "persist_ms": _summary(persists),
        "payload_bytes": _summary([size for values in payload_bytes.values() for size in values]),
        "calls": {"structured": structured_calls, "legacy": legacy_calls},
        "attribution": {
            "run_share": round(sum(runs) / sum(totals), 4) if totals and sum(totals) else 0.0,
            "persist_share": round(sum(persists) / sum(totals), 4) if totals and sum(totals) else 0.0,
        },
    }


def main(argv=None) -> int:
    os.environ.setdefault("MCL_PROFILE", "1")
    parser = argparse.ArgumentParser(description="Runtime V2 latency/size baseline")
    parser.add_argument("--source", default=os.getenv("MCL_POC_SPACE", str(kanban_harness.DEFAULT_SOURCE_SPACE)))
    parser.add_argument("--iterations", type=int, default=10)
    parser.add_argument("--out", default="")
    args = parser.parse_args(argv)
    source = Path(args.source).expanduser().resolve()
    if not (source / "main.mcs").is_file():
        print(f"source Space not found: {source}", file=sys.stderr)
        return 2

    report: Dict[str, Any] = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "source_space": str(source),
        "iterations": args.iterations,
        "python": sys.version.split()[0],
        "modes": {},
    }
    with tempfile.TemporaryDirectory(prefix="mcl-bench-") as workspace:
        for index, mode in enumerate(("strict", "legacy")):
            spaces_root = Path(workspace) / f"{mode}-{index}"
            spaces_root.mkdir()
            space_id = f"bench-{mode}"
            kanban_harness.prepare_space(source, spaces_root, runtime=mode, name=space_id)
            with kanban_harness.ReferenceServer(spaces_root) as server:
                report["modes"][mode] = _measure_chain(server, space_id, args.iterations)

    _print_table(report)
    output = Path(args.out).expanduser() if args.out else RESULTS_DIR / f"runtime-bench-{datetime.now().strftime('%Y%m%d-%H%M')}.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nraw results: {output}")
    return 0


def _print_table(report: Dict[str, Any]) -> None:
    print(f"# Runtime V2 baseline ({report['generated_at']}, {report['iterations']} iterations/step)\n")
    print("| step | strict p50 | strict p95 | legacy p50 | legacy p95 | strict B | legacy B |")
    print("| :--- | ---: | ---: | ---: | ---: | ---: | ---: |")
    strict = report["modes"]["strict"]
    legacy = report["modes"]["legacy"]
    for step in STEPS:
        print(
            "| {step} | {sp50} | {sp95} | {lp50} | {lp95} | {sb} | {lb} |".format(
                step=step,
                sp50=strict["steps"][step]["latency_ms"]["p50"],
                sp95=strict["steps"][step]["latency_ms"]["p95"],
                lp50=legacy["steps"][step]["latency_ms"]["p50"],
                lp95=legacy["steps"][step]["latency_ms"]["p95"],
                sb=round(strict["steps"][step]["payload_bytes"]["p50"]),
                lb=round(legacy["steps"][step]["payload_bytes"]["p50"]),
            )
        )
    print("\n| mode | invoke p50 | method run p50 | persist p50 | run share | persist share | structured/legacy calls |")
    print("| :--- | ---: | ---: | ---: | ---: | ---: | :--- |")
    for mode in ("strict", "legacy"):
        data = report["modes"][mode]
        print(
            f"| {mode} | {data['overall']['p50']} | {data['run_ms']['p50']} | {data['persist_ms']['p50']} | "
            f"{data['attribution']['run_share']:.1%} | {data['attribution']['persist_share']:.1%} | "
            f"{data['calls']['structured']}/{data['calls']['legacy']} |"
        )


if __name__ == "__main__":
    raise SystemExit(main())
