"""Capability audit trail.

Every port call produces one structured record (host log + bounded in-memory
ring).  Records carry the capability/operation, whether it succeeded, the stable
code, duration and byte count, and the invoking Space/method/trace; values and
secrets are never recorded.
"""

from __future__ import annotations

import logging
from collections import deque
from datetime import datetime, timezone
from typing import Any, Deque, Dict, List, Optional

logger = logging.getLogger("mcl.capability")


class CapabilityAudit:
    def __init__(self, *, enabled: bool = True, limit: int = 256) -> None:
        self.enabled = bool(enabled)
        self.limit = max(1, int(limit))
        self._records: Deque[Dict[str, Any]] = deque(maxlen=self.limit)
        self._counts: Dict[str, int] = {}
        self._failure_counts: Dict[str, int] = {}

    def record(
        self,
        *,
        capability: str,
        operation: str,
        ok: bool,
        code: str = "",
        duration_ms: float = 0.0,
        bytes_count: int = 0,
        target: str = "",
        context: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        payload_context = dict(context or {})
        record = {
            "at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "capability": str(capability),
            "operation": str(operation),
            "ok": bool(ok),
            "code": str(code or ""),
            "duration_ms": round(float(duration_ms or 0.0), 3),
            "bytes": int(bytes_count or 0),
            "target": str(target or ""),
            "space_id": str(payload_context.get("space_id") or ""),
            "method": str(payload_context.get("method_name") or payload_context.get("method") or ""),
            "trace_id": str(payload_context.get("trace_id") or ""),
        }
        self._counts[str(capability)] = self._counts.get(str(capability), 0) + 1
        if not ok:
            self._failure_counts[str(code or "CAPABILITY_FAILURE")] = (
                self._failure_counts.get(str(code or "CAPABILITY_FAILURE"), 0) + 1
            )
        if self.enabled:
            self._records.append(record)
            logger.info(
                "capability=%s operation=%s ok=%s code=%s duration_ms=%.3f bytes=%s target=%s space=%s method=%s",
                record["capability"],
                record["operation"],
                record["ok"],
                record["code"],
                record["duration_ms"],
                record["bytes"],
                record["target"],
                record["space_id"],
                record["method"],
            )
        return record

    def recent(self, limit: int = 50) -> List[Dict[str, Any]]:
        count = max(0, int(limit))
        return list(self._records)[-count:]

    def status(self) -> Dict[str, Any]:
        return {
            "enabled": self.enabled,
            "calls": dict(self._counts),
            "failures": dict(self._failure_counts),
            "recent": self.recent(25),
        }
