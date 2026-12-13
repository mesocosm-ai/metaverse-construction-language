"""Shared request/result models for host capability ports.

Ports never expose the host environment directly.  Each call carries an
explicit capability/operation pair; expected failures are returned as data with
a stable code instead of leaking host exceptions into a Space method.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Optional

# Stable capability failure codes (also documented in the runtime contract).
CAPABILITY_UNAVAILABLE = "CAPABILITY_UNAVAILABLE"
CAPABILITY_DENIED = "CAPABILITY_DENIED"
CAPABILITY_INVALID_REQUEST = "CAPABILITY_INVALID_REQUEST"
CAPABILITY_LIMIT_EXCEEDED = "CAPABILITY_LIMIT_EXCEEDED"
CAPABILITY_TIMEOUT = "CAPABILITY_TIMEOUT"
CAPABILITY_CANCELLED = "CAPABILITY_CANCELLED"
CAPABILITY_ADAPTER_MISSING = "CAPABILITY_ADAPTER_MISSING"
CAPABILITY_FAILURE = "CAPABILITY_FAILURE"


@dataclass(frozen=True)
class CapabilityFailure:
    code: str
    message: str
    retryable: bool = False
    details: Dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> Dict[str, Any]:
        return {
            "code": self.code,
            "message": self.message,
            "retryable": bool(self.retryable),
            "details": dict(self.details or {}),
        }


@dataclass(frozen=True)
class CapabilityRequest:
    capability: str
    operation: str
    params: Dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> Dict[str, Any]:
        return {
            "capability": self.capability,
            "operation": self.operation,
            "params": dict(self.params or {}),
        }


@dataclass(frozen=True)
class CapabilityResult:
    ok: bool
    value: Any = None
    error: Optional[CapabilityFailure] = None
    meta: Dict[str, Any] = field(default_factory=dict)

    def unwrap(self) -> Any:
        if self.ok:
            return self.value
        failure = self.error or CapabilityFailure(CAPABILITY_FAILURE, "能力调用失败")
        raise CapabilityError(failure)

    def as_dict(self) -> Dict[str, Any]:
        payload: Dict[str, Any] = {"ok": bool(self.ok), "meta": dict(self.meta or {})}
        if self.ok:
            payload["value"] = self.value
        else:
            payload["error"] = (self.error or CapabilityFailure(CAPABILITY_FAILURE, "能力调用失败")).as_dict()
        return payload


class CapabilityError(Exception):
    """Host-side/capability exception carrying a stable failure code."""

    def __init__(self, failure: CapabilityFailure) -> None:
        super().__init__(failure.message)
        self.failure = failure
        self.code = failure.code
        self.message = failure.message
        self.retryable = bool(failure.retryable)
        self.details = dict(failure.details or {})

    @classmethod
    def from_result(cls, result: CapabilityResult) -> "CapabilityError":
        return cls(result.error or CapabilityFailure(CAPABILITY_FAILURE, "能力调用失败"))
