"""``env`` capability: read-only, allowlisted environment variables."""

from __future__ import annotations

import os
from typing import Any, Dict, Tuple

from .base import CapabilityPort
from .models import (
    CAPABILITY_DENIED,
    CAPABILITY_UNAVAILABLE,
    CapabilityError,
    CapabilityFailure,
    CapabilityResult,
)


class EnvCapability(CapabilityPort):
    name = "env"

    @property
    def enabled(self) -> bool:
        return self.config.env_enabled

    def get(self, key: Any) -> CapabilityResult:
        name = str(key or "").strip()

        def run(_timeout: int) -> Tuple[Any, Dict[str, Any]]:
            if not name:
                raise CapabilityError(
                    CapabilityFailure("CAPABILITY_INVALID_REQUEST", "环境变量名不能为空")
                )
            if name not in self.config.env_keys:
                raise CapabilityError(
                    CapabilityFailure(CAPABILITY_DENIED, f"环境变量 {name} 不在允许列表内")
                )
            if name not in os.environ:
                raise CapabilityError(
                    CapabilityFailure(CAPABILITY_UNAVAILABLE, f"环境变量 {name} 未设置")
                )
            return os.environ[name], {}

        return self.call("get", run, target=name)

    def keys(self) -> CapabilityResult:
        def run(_timeout: int) -> Tuple[Any, Dict[str, Any]]:
            return [name for name in self.config.env_keys if name in os.environ], {}

        return self.call("keys", run)
