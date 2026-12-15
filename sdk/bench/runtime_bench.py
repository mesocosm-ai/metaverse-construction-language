"""Runtime V2 latency/size baseline.

Runs the kanban chain on two identical isolated copies of a Space — one in
``legacy`` mode (pre-v2: flat dispatch + ``exec`` + full-state patches) and one
in ``strict`` mode (isolated contract + structured interpreter + diff patches) —
and reports per-step p50/p95, payload sizes and where the time went.

The report deliberately separates the interpreter from persistence: the
Space's own ``_snapshot_all()`` and the host's whole-document ``data.json`` write
are measured independently, so a hot snapshot is never credited to (or blamed
on) the new executor.

    MCL_PROFILE=1 python sdk/bench/runtime_bench.py --source ./path/to/kanban --iterations 20
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import tempfile
import time
import tracemalloc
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


def _measure_chain(
    server: kanban_harness.ReferenceServer,
    space_id: str,
    iterations: int,
    *,
    engine: str = "",
    measure_memory: bool = False,
) -> Dict[str, Any]:
    if engine:
        server.backend.runtime.executor.engine = engine
    chain = kanban_harness.KanbanChain(server, space_id)
    chain.load()
    chain._invoke("init")
    task = chain.pick_task()

    latency: Dict[str, List[float]] = {step: [] for step in STEPS}
    run_ms: Dict[str, List[float]] = {step: [] for step in STEPS}
    persist_ms: Dict[str, List[float]] = {step: [] for step in STEPS}
    payload_bytes: Dict[str, List[float]] = {step: [] for step in STEPS}
    peak_kb: Dict[str, List[float]] = {step: [] for step in STEPS}
    totals: List[float] = []
    runs: List[float] = []
    persists: List[float] = []
    structured_calls = 0
    legacy_calls = 0
    steps_total = 0

    def timed(step: str, method: str, args: Dict[str, Any] = None) -> Dict[str, Any]:
        started = time.perf_counter()
        if measure_memory:
            tracemalloc.start()
        try:
            if step == "reload":
                chain.load()
                response = chain._invoke("init")
            else:
                response = chain._invoke(method, args or {})
            peak = tracemalloc.get_traced_memory()[1] if measure_memory else 0
        finally:
            if measure_memory:
                tracemalloc.stop()
        if measure_memory:
            peak_kb[step].append(round(peak / 1024.0, 3))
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
        timings = response.get("timings") or {}
        nonlocal steps_total
        steps_total += int(timings.get("interpreter_steps") or 0)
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
                "peak_kb": _summary(peak_kb[step]),
            }
            for step in STEPS
        },
        "overall": _summary(totals),
        "run_ms": _summary(runs),
        "persist_ms": _summary(persists),
        "payload_bytes": _summary([size for values in payload_bytes.values() for size in values]),
        "calls": {"structured": structured_calls, "legacy": legacy_calls},
        "interpreter_steps": steps_total,
        "us_per_step": round(
            (sum(sum(values) for values in persist_ms.values()) * 1000.0 / steps_total)
            if steps_total
            else 0.0,
            3,
        ),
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
    parser.add_argument(
        "--engines",
        default="compiled,tree,legacy",
        help="comma-separated engines: compiled, tree, legacy",
    )
    parser.add_argument("--memory", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--memory-iterations", type=int, default=1)
    parser.add_argument("--out", default="")
    args = parser.parse_args(argv)
    source = Path(args.source).expanduser().resolve()
    if not (source / "main.mcs").is_file():
        print(f"source Space not found: {source}", file=sys.stderr)
        return 2
    engines = [item.strip().lower() for item in str(args.engines or "").split(",") if item.strip()]
    specs = {
        "compiled": ("strict", "compiled"),
        "tree": ("strict", "tree"),
        "legacy": ("legacy", "legacy"),
    }
    unknown = [engine for engine in engines if engine not in specs]
    if unknown:
        print(f"unknown engines: {', '.join(unknown)}", file=sys.stderr)
        return 2

    report: Dict[str, Any] = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "source_space": str(source),
        "iterations": args.iterations,
        "python": sys.version.split()[0],
        "memory": "tracemalloc peak per HTTP step (includes loopback/serialization overhead)",
        "modes": {},
    }
    with tempfile.TemporaryDirectory(prefix="mcl-bench-") as workspace:
        for index, engine in enumerate(engines):
            runtime_mode, executor_engine = specs[engine]
            spaces_root = Path(workspace) / f"{engine}-{index}"
            spaces_root.mkdir()
            space_id = f"bench-{engine}"
            kanban_harness.prepare_space(source, spaces_root, runtime=runtime_mode, name=space_id)
            with kanban_harness.ReferenceServer(spaces_root) as server:
                report["modes"][engine] = _measure_chain(
                    server,
                    space_id,
                    args.iterations,
                    engine=executor_engine,
                )
            if args.memory:
                memory_root = Path(workspace) / f"{engine}-{index}-memory"
                memory_root.mkdir()
                memory_id = f"bench-{engine}-memory"
                kanban_harness.prepare_space(source, memory_root, runtime=runtime_mode, name=memory_id)
                with kanban_harness.ReferenceServer(memory_root) as server:
                    memory_report = _measure_chain(
                        server,
                        memory_id,
                        max(1, args.memory_iterations),
                        engine=executor_engine,
                        measure_memory=True,
                    )
                for step in STEPS:
                    report["modes"][engine]["steps"][step]["peak_kb"] = memory_report["steps"][step]["peak_kb"]

    _print_table(report)
    output = Path(args.out).expanduser() if args.out else RESULTS_DIR / f"runtime-bench-{datetime.now().strftime('%Y%m%d-%H%M')}.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nraw results: {output}")
    return 0


def _print_table(report: Dict[str, Any]) -> None:
    engines = list((report.get("modes") or {}).keys())
    print(f"# Runtime baseline ({report['generated_at']}, {report['iterations']} iterations/step)\n")
    header = "| step | " + " | ".join(f"{engine} p50 | {engine} p95 | {engine} B | {engine} KB |" for engine in engines) + " |"
    print(header)
    print("| :--- | " + " | ".join("---: | ---: | ---: | ---:" for _ in engines) + " |")
    for step in STEPS:
        cells = []
        for engine in engines:
            data = report["modes"][engine]["steps"][step]
            cells.append(str(data["latency_ms"]["p50"]))
            cells.append(str(data["latency_ms"]["p95"]))
            cells.append(str(round(data["payload_bytes"]["p50"])))
            cells.append(str(round(data["peak_kb"]["p50"])))
        print(f"| {step} | " + " | ".join(cells) + " |")
    print("\n| mode | invoke p50 | method run p50 | persist p50 | peak KB p50 | us/step | steps | run share | persist share | structured/legacy calls |")
    print("| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :--- |")
    for engine in engines:
        data = report["modes"][engine]
        peak = _summary([
            step["peak_kb"]["p50"] for step in data["steps"].values()
        ])["p50"]
        print(
            f"| {engine} | {data['overall']['p50']} | {data['run_ms']['p50']} | {data['persist_ms']['p50']} | "
            f"{peak} | {data['us_per_step']} | {data['interpreter_steps']} | "
            f"{data['attribution']['run_share']:.1%} | {data['attribution']['persist_share']:.1%} | "
            f"{data['calls']['structured']}/{data['calls']['legacy']} |"
        )


if __name__ == "__main__":
    raise SystemExit(main())
