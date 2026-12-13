"""Aggregate of the six host capability ports for one runtime."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Optional

from .audit import CapabilityAudit
from .config import CapabilityConfig
from .documents import DocumentsCapability
from .env import EnvCapability
from .facades import build_facades
from .files import FilesCapability
from .http import HttpCapability
from .models import CapabilityError, CapabilityResult
from .tasks import TasksCapability
from .urls import UrlsCapability


@dataclass(frozen=True)
class CapabilityInvocation:
    """One invocation-scoped view: ports share its budget and audit context."""

    bindings: Dict[str, Any] = field(default_factory=dict)
    facade_modules: Dict[str, Any] = field(default_factory=dict)
    extra_builtins: Dict[str, Any] = field(default_factory=dict)
    extra_exceptions: Dict[str, Any] = field(default_factory=dict)
    compat_imports: bool = False


class CapabilityRuntime:
    def __init__(self, config: Optional[CapabilityConfig] = None) -> None:
        self.config = config or CapabilityConfig.from_env()
        self.audit = CapabilityAudit(enabled=self.config.audit_enabled)
        self.http = HttpCapability(self.config, self.audit)
        self.urls = UrlsCapability(self.config, self.audit)
        self.files = FilesCapability(self.config, self.audit)
        self.documents = DocumentsCapability(self.config, self.audit)
        self.documents.runtime = self
        self.env = EnvCapability(self.config, self.audit)
        self.tasks = TasksCapability(self.config, self.audit)
        self._ports: Dict[str, Any] = {
            "http": self.http,
            "urls": self.urls,
            "files": self.files,
            "documents": self.documents,
            "env": self.env,
            "tasks": self.tasks,
        }

    # -- factory ---------------------------------------------------------
    @classmethod
    def from_env(cls, env: Optional[Dict[str, str]] = None, *, spaces_root: Optional[str] = None) -> "CapabilityRuntime":
        return cls(CapabilityConfig.from_env(env, spaces_root=spaces_root))

    @classmethod
    def disabled(cls) -> "CapabilityRuntime":
        return cls(CapabilityConfig())

    # -- invocation ------------------------------------------------------
    def invocation(
        self,
        budget: Any = None,
        context: Optional[Dict[str, Any]] = None,
        *,
        compat_imports: Optional[bool] = None,
    ) -> CapabilityInvocation:
        context_payload = dict(context or {})
        bindings: Dict[str, Any] = {}
        clones: Dict[str, Any] = {}
        for name, port in self._ports.items():
            clone = port.with_invocation(budget, context_payload)
            clones[name] = clone
            bindings[name] = clone
        # The documents port needs the invocation-scoped files port so path
        # guards and budget/audit accounting stay the same object.
        clones["documents"].files_port = clones["files"]
        facade_modules: Dict[str, Any] = {}
        extra_builtins: Dict[str, Any] = {}
        enabled = self.config.compat_imports if compat_imports is None else bool(compat_imports)
        if enabled:
            facade_modules, extra_builtins = build_facades(clones, self.config, budget)
        return CapabilityInvocation(
            bindings=bindings,
            facade_modules=facade_modules,
            extra_builtins=extra_builtins,
            extra_exceptions={"CapabilityError": CapabilityError, "CapabilityResult": CapabilityResult},
            compat_imports=enabled,
        )

    # -- introspection ---------------------------------------------------
    def enabled(self, name: str) -> bool:
        port = self._ports.get(str(name))
        return bool(port is not None and port.enabled)

    def status(self) -> Dict[str, Any]:
        return {
            "config": self.config.summary(),
            "enabled": {name: bool(port.enabled) for name, port in self._ports.items()},
            "audit": self.audit.status(),
            "compat_imports": self.config.compat_imports,
        }
