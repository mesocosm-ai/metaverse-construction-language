"""Optional worker-isolation prototype for one flow invocation.

This is deliberately **not** the host default.  It proves the boundary the
multi-tenant stage will need: the method body runs in a child process with its
own memory limit, the parent owns the wall clock and cancellation, and a stuck
program is terminated instead of hanging the host.

The prototype executes the flow IR only; ``self``/``db``/capability ports are
not serialized yet.  ``run_flow_in_worker`` is therefore a narrow API used by
tests and future isolation work, not a drop-in replacement for ``execute``.
"""

from __future__ import annotations

import multiprocessing
import pickle
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, Mapping, Optional

from .compiled import compile_program
from .interpreter import (
    Bindings,
    ExecutionBudget,
    ExecutionControlError,
    InterpretationError,
)


@dataclass
class WorkerResult:
    ok: bool
    value: Any = None
    error_code: str = ""
    error_message: str = ""
    steps: int = 0
    duration_ms: float = 0.0
    killed: bool = False
    meta: Dict[str, Any] = field(default_factory=dict)


def _worker_main(connection: Any, payload: Dict[str, Any]) -> None:
    """Child entry point: run one program and send a serializable verdict."""

    memory_mb = int(payload.get("max_memory_mb") or 0)
    if memory_mb > 0:
        try:
            import resource

            limit = memory_mb * 1024 * 1024
            resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
        except Exception:  # pragma: no cover - platform dependent
            pass
    try:
        program = compile_program(payload.get("ir") or {})
        budget = ExecutionBudget(
            max_steps=int(payload.get("max_steps") or 200_000),
            max_depth=int(payload.get("max_depth") or 32),
            deadline_ms=int(payload.get("deadline_ms") or 30_000),
        )
        bindings = Bindings(globals={"data": payload.get("data") or {}}, builtins={})
        value = _run_program(program, bindings, budget, payload.get("inputs") or {})
        verdict = {
            "ok": True,
            "value": value,
            "steps": budget.steps,
        }
        try:
            connection.send(verdict)
        except (pickle.PickleError, TypeError, AttributeError) as exc:
            connection.send(
                {
                    "ok": False,
                    "error_code": "RESULT_NOT_SERIALIZABLE",
                    "error_message": str(exc),
                    "steps": budget.steps,
                }
            )
    except (InterpretationError, ExecutionControlError) as exc:
        connection.send(
            {
                "ok": False,
                "error_code": getattr(exc, "code", "EXECUTION_FAILURE"),
                "error_message": getattr(exc, "message", str(exc)),
                "steps": 0,
            }
        )
    except Exception as exc:  # pragma: no cover - defensive
        connection.send(
            {
                "ok": False,
                "error_code": "EXECUTION_FAILURE",
                "error_message": f"{type(exc).__name__}: {exc}",
                "steps": 0,
            }
        )
    finally:
        try:
            connection.close()
        except Exception:
            pass


def _run_program(program: Any, bindings: Bindings, budget: ExecutionBudget, inputs: Mapping[str, Any]) -> Any:
    # Reuse the public interpreter entry without constructing a second
    # interpreter class just for the prototype.
    from .compiled import CompiledFlowInterpreter

    interpreter = CompiledFlowInterpreter(bindings, budget, program=program)
    return interpreter.run({}, dict(inputs))


def run_flow_in_worker(
    ir: Mapping[str, Any],
    inputs: Optional[Mapping[str, Any]] = None,
    *,
    data: Optional[Mapping[str, Any]] = None,
    max_steps: int = 200_000,
    max_depth: int = 32,
    deadline_ms: int = 30_000,
    max_memory_mb: int = 0,
    timeout_ms: Optional[int] = None,
    cancel_event: Any = None,
) -> WorkerResult:
    started = time.perf_counter()
    # ``spawn`` re-imports the main module, which breaks when the caller is a
    # REPL/stdin; ``fork`` is available on POSIX and is enough for a prototype
    # that only needs a memory boundary and a killable child.
    try:
        context = multiprocessing.get_context("fork")
    except ValueError:  # pragma: no cover - Windows
        context = multiprocessing.get_context("spawn")
    parent, child = context.Pipe(duplex=False)
    payload = {
        "ir": dict(ir or {}),
        "inputs": dict(inputs or {}),
        "data": dict(data or {}),
        "max_steps": int(max_steps),
        "max_depth": int(max_depth),
        "deadline_ms": int(deadline_ms),
        "max_memory_mb": int(max_memory_mb),
        "token": uuid.uuid4().hex,
    }
    process = context.Process(target=_worker_main, args=(child, payload), daemon=True)
    process.start()
    child.close()
    effective_timeout = int(timeout_ms) if timeout_ms is not None else int(deadline_ms)
    effective_timeout = max(1, min(effective_timeout, int(deadline_ms)))
    deadline = time.monotonic() + effective_timeout / 1000.0
    try:
        while True:
            if cancel_event is not None:
                try:
                    if cancel_event.is_set():
                        process.terminate()
                        return WorkerResult(
                            ok=False,
                            error_code="EXECUTION_CANCELLED",
                            error_message="执行已取消",
                            killed=True,
                            duration_ms=(time.perf_counter() - started) * 1000.0,
                        )
                except Exception:  # pragma: no cover - defensive
                    pass
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                process.terminate()
                return WorkerResult(
                    ok=False,
                    error_code="EXECUTION_TIMEOUT",
                    error_message=f"worker 超过 {effective_timeout}ms",
                    killed=True,
                    duration_ms=(time.perf_counter() - started) * 1000.0,
                )
            if parent.poll(min(remaining, 0.05)):
                try:
                    verdict = parent.recv()
                except EOFError:
                    verdict = {
                        "ok": False,
                        "error_code": "EXECUTION_FAILURE",
                        "error_message": "worker 提前退出",
                    }
                return WorkerResult(
                    ok=bool(verdict.get("ok")),
                    value=verdict.get("value"),
                    error_code=str(verdict.get("error_code") or ""),
                    error_message=str(verdict.get("error_message") or ""),
                    steps=int(verdict.get("steps") or 0),
                    duration_ms=(time.perf_counter() - started) * 1000.0,
                )
            if not process.is_alive():
                return WorkerResult(
                    ok=False,
                    error_code="EXECUTION_FAILURE",
                    error_message="worker 异常退出",
                    duration_ms=(time.perf_counter() - started) * 1000.0,
                )
    finally:
        try:
            parent.close()
        except Exception:
            pass
        if process.is_alive():
            process.terminate()
        process.join(timeout=1)
