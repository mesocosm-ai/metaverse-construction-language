"""Shared plumbing for capability ports: budgeting, auditing, result shaping."""

from __future__ import annotations

import time
from typing import Any, Callable, Dict, Optional, Tuple

from .audit import CapabilityAudit
from .config import CapabilityConfig
from .models import (
    CAPABILITY_CANCELLED,
    CAPABILITY_FAILURE,
    CAPABILITY_LIMIT_EXCEEDED,
    CAPABILITY_TIMEOUT,
    CAPABILITY_UNAVAILABLE,
    CapabilityError,
    CapabilityFailure,
    CapabilityResult,
)


class CapabilityPort:
    name = ""

    def __init__(
        self,
        config: CapabilityConfig,
        audit: CapabilityAudit,
        *,
        budget: Any = None,
        context: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.config = config
        self.audit = audit
        self.budget = budget
        self.context = dict(context or {})

    # -- invocation-scoped copy -----------------------------------------
    def with_invocation(self, budget: Any, context: Optional[Dict[str, Any]] = None) -> "CapabilityPort":
        clone = object.__new__(type(self))
        clone.__dict__.update(self.__dict__)
        clone.budget = budget
        clone.context = dict(context or {})
        return clone

    @property
    def enabled(self) -> bool:
        return False

    # -- result helpers --------------------------------------------------
    def _ok(self, value: Any, **meta: Any) -> CapabilityResult:
        return CapabilityResult(ok=True, value=value, meta=dict(meta))

    def _fail(self, code: str, message: str, *, retryable: bool = False, **details: Any) -> CapabilityResult:
        return CapabilityResult(
            ok=False,
            error=CapabilityFailure(code=code, message=message, retryable=retryable, details=dict(details)),
        )

    def unavailable(self, operation: str) -> CapabilityResult:
        return self._fail(
            CAPABILITY_UNAVAILABLE,
            f"能力端口 {self.name} 未配置（{operation}）",
        )

    # -- one audited call ------------------------------------------------
    def call(
        self,
        operation: str,
        fn: Callable[[int], Tuple[Any, Dict[str, Any]]],
        *,
        target: str = "",
        timeout_ms: Optional[int] = None,
        default_timeout_ms: Optional[int] = None,
    ) -> CapabilityResult:
        if not self.enabled:
            result = self.unavailable(operation)
            self.audit.record(
                capability=self.name,
                operation=operation,
                ok=False,
                code=CAPABILITY_UNAVAILABLE,
                target=target,
                context=self.context,
            )
            return result
        started = time.perf_counter()
        effective_timeout = self._effective_timeout_ms(timeout_ms, default_timeout_ms)
        try:
            if self.budget is not None:
                self.budget.note_io()
            if effective_timeout <= 0:
                raise CapabilityError(
                    CapabilityFailure(CAPABILITY_TIMEOUT, "能力调用没有剩余墙钟预算")
                )
            value, meta = fn(effective_timeout)
            duration_ms = (time.perf_counter() - started) * 1000.0
            self.audit.record(
                capability=self.name,
                operation=operation,
                ok=True,
                duration_ms=duration_ms,
                bytes_count=int((meta or {}).get("bytes") or 0),
                target=target,
                context=self.context,
            )
            return CapabilityResult(ok=True, value=value, meta=dict(meta or {}))
        except CapabilityError as exc:
            return self._record_failure(operation, exc.failure, started, target)
        except TimeoutError as exc:
            return self._record_failure(
                operation,
                CapabilityFailure(CAPABILITY_TIMEOUT, str(exc) or "能力调用超时", retryable=True),
                started,
                target,
            )
        except MemoryError as exc:
            return self._record_failure(
                operation,
                CapabilityFailure(CAPABILITY_LIMIT_EXCEEDED, f"内存上限: {exc}"),
                started,
                target,
            )
        except Exception as exc:  # noqa: BLE001 - surfaced as a stable result
            return self._record_failure(
                operation,
                CapabilityFailure(CAPABILITY_FAILURE, f"{type(exc).__name__}: {exc}"),
                started,
                target,
            )

    def _record_failure(
        self,
        operation: str,
        failure: CapabilityFailure,
        started: float,
        target: str,
    ) -> CapabilityResult:
        duration_ms = (time.perf_counter() - started) * 1000.0
        self.audit.record(
            capability=self.name,
            operation=operation,
            ok=False,
            code=failure.code,
            duration_ms=duration_ms,
            target=target,
            context=self.context,
        )
        return CapabilityResult(ok=False, error=failure)

    def _effective_timeout_ms(
        self,
        requested: Optional[int],
        default: Optional[int],
    ) -> int:
        candidate = int(requested) if requested is not None else int(default or 30_000)
        if candidate <= 0:
            candidate = 1
        if self.budget is not None:
            remaining = int(self.budget.remaining_ms())
            if remaining <= 0:
                return 0
            return min(candidate, remaining)
        return candidate

    def _cancelled(self) -> bool:
        if self.budget is None or self.budget.cancel_event is None:
            return False
        try:
            return bool(self.budget.cancel_event.is_set())
        except Exception:  # pragma: no cover - defensive
            return False

    def _remaining_ms(self) -> Optional[int]:
        if self.budget is None:
            return None
        return int(self.budget.remaining_ms())


__all__ = [
    "CAPABILITY_CANCELLED",
    "CapabilityPort",
]
