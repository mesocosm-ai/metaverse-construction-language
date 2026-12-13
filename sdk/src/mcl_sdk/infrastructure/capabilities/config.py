"""Capability port configuration (deny by default).

Every host capability starts disabled.  A host opts in by naming the domains,
roots, env keys or tasks it trusts; there is no implicit "current directory" or
"all environment" fallback.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, Mapping, Optional, Tuple

_TRUE = {"1", "true", "yes", "on"}
_FALSE = {"0", "false", "no", "off", ""}

# Neutral upstream default; overridable per host through ``MCL_CAP_HTTP_UA``.
DEFAULT_HTTP_USER_AGENT = "MCL-Capability/1.0"


def _as_bool(raw: Any, default: bool = False) -> bool:
    if raw is None:
        return default
    text = str(raw).strip().lower()
    if text in _TRUE:
        return True
    if text in _FALSE:
        return False
    return default


def _as_int(raw: Any, default: int, *, minimum: int = 1) -> int:
    try:
        value = int(str(raw).strip())
    except (TypeError, ValueError):
        return default
    return max(minimum, value)


def _as_list(raw: Any) -> Tuple[str, ...]:
    if raw is None:
        return ()
    values = []
    for item in str(raw).replace("\n", ",").split(","):
        text = item.strip()
        if text:
            values.append(text)
    return tuple(values)


@dataclass(frozen=True)
class TaskSpec:
    name: str
    argv: Tuple[str, ...]
    cwd: str = ""
    timeout_ms: int = 60_000
    max_output_bytes: int = 1_000_000
    env: Mapping[str, str] = field(default_factory=dict)


def _parse_tasks(payload: Any) -> Dict[str, TaskSpec]:
    if not isinstance(payload, Mapping):
        return {}
    rows = payload.get("tasks") if "tasks" in payload else payload
    if not isinstance(rows, Mapping):
        return {}
    tasks: Dict[str, TaskSpec] = {}
    for name, spec in rows.items():
        if not isinstance(spec, Mapping):
            continue
        argv = spec.get("argv")
        if not isinstance(argv, list) or not argv:
            continue
        argv_items = tuple(str(item) for item in argv)
        env = spec.get("env")
        env_items = {str(key): str(value) for key, value in env.items()} if isinstance(env, Mapping) else {}
        tasks[str(name)] = TaskSpec(
            name=str(name),
            argv=argv_items,
            cwd=str(spec.get("cwd") or ""),
            timeout_ms=_as_int(spec.get("timeout_ms"), 60_000),
            max_output_bytes=_as_int(spec.get("max_output_bytes"), 1_000_000),
            env=env_items,
        )
    return tasks


@dataclass(frozen=True)
class CapabilityConfig:
    """Resolved, immutable capability policy for one host process."""

    http_hosts: Tuple[str, ...] = ()
    http_allow_private: bool = False
    http_allow_http: bool = False
    http_max_bytes: int = 2_000_000
    http_timeout_ms: int = 30_000
    http_max_redirects: int = 3
    http_user_agent: str = DEFAULT_HTTP_USER_AGENT
    files_roots: Tuple[Path, ...] = ()
    files_max_bytes: int = 64_000_000
    documents_max_bytes: int = 64_000_000
    documents_max_rows: int = 5_000
    docx_adapter: str = ""
    pdf_adapter: str = ""
    env_keys: Tuple[str, ...] = ()
    tasks: Mapping[str, TaskSpec] = field(default_factory=dict)
    tasks_max_output_bytes: int = 1_000_000
    audit_enabled: bool = True
    compat_imports: bool = False
    base_dir: Path = field(default_factory=lambda: Path.cwd())

    @classmethod
    def from_env(
        cls,
        env: Optional[Mapping[str, str]] = None,
        *,
        spaces_root: Optional[str] = None,
    ) -> "CapabilityConfig":
        source = dict(os.environ if env is None else env)
        roots: list[Path] = []
        for item in _as_list(source.get("MCL_CAP_FILES_ROOTS")):
            try:
                roots.append(Path(item).expanduser().resolve())
            except OSError:
                continue
        base_dir = Path(str(source.get("MCL_CAP_BASE_DIR") or Path.cwd())).expanduser()
        try:
            base_dir = base_dir.resolve()
        except OSError:
            base_dir = Path.cwd()
        tasks: Dict[str, TaskSpec] = {}
        tasks_file = str(source.get("MCL_CAP_TASKS_FILE") or "").strip()
        if tasks_file:
            try:
                with open(Path(tasks_file).expanduser(), "r", encoding="utf-8") as handle:
                    tasks = _parse_tasks(json.load(handle))
            except (OSError, ValueError):
                tasks = {}
        return cls(
            http_hosts=tuple(host.lower() for host in _as_list(source.get("MCL_CAP_HTTP_HOSTS"))),
            http_allow_private=_as_bool(source.get("MCL_CAP_HTTP_ALLOW_PRIVATE")),
            http_allow_http=_as_bool(source.get("MCL_CAP_HTTP_ALLOW_HTTP")),
            http_max_bytes=_as_int(source.get("MCL_CAP_HTTP_MAX_BYTES"), 2_000_000),
            http_timeout_ms=_as_int(source.get("MCL_CAP_HTTP_TIMEOUT_MS"), 30_000),
            http_max_redirects=_as_int(source.get("MCL_CAP_HTTP_MAX_REDIRECTS"), 3, minimum=0),
            http_user_agent=(
                str(source.get("MCL_CAP_HTTP_UA") or DEFAULT_HTTP_USER_AGENT).strip()
                or DEFAULT_HTTP_USER_AGENT
            ),
            files_roots=tuple(roots),
            files_max_bytes=_as_int(source.get("MCL_CAP_FILES_MAX_BYTES"), 64_000_000),
            documents_max_bytes=_as_int(source.get("MCL_CAP_DOCUMENTS_MAX_BYTES"), 64_000_000),
            documents_max_rows=_as_int(source.get("MCL_CAP_DOCUMENTS_MAX_ROWS"), 5_000),
            docx_adapter=str(source.get("MCL_CAP_DOCX_ADAPTER") or "").strip(),
            pdf_adapter=str(source.get("MCL_CAP_PDF_ADAPTER") or "").strip(),
            env_keys=_as_list(source.get("MCL_CAP_ENV_KEYS")),
            tasks=tasks,
            tasks_max_output_bytes=_as_int(
                source.get("MCL_CAP_TASKS_MAX_OUTPUT_BYTES"), 1_000_000
            ),
            audit_enabled=_as_bool(source.get("MCL_CAP_AUDIT"), True),
            compat_imports=_as_bool(source.get("MCL_CAP_COMPAT_IMPORTS"), False),
            base_dir=base_dir,
        )

    # -- derived switches -------------------------------------------------
    @property
    def http_enabled(self) -> bool:
        return bool(self.http_hosts)

    @property
    def files_enabled(self) -> bool:
        return bool(self.files_roots)

    @property
    def env_enabled(self) -> bool:
        return bool(self.env_keys)

    @property
    def tasks_enabled(self) -> bool:
        return bool(self.tasks)

    def summary(self) -> Dict[str, Any]:
        """A redacted policy summary safe to return over the wire."""

        return {
            "http": {
                "enabled": self.http_enabled,
                "hosts": list(self.http_hosts),
                "allow_private": self.http_allow_private,
                "max_bytes": self.http_max_bytes,
                "timeout_ms": self.http_timeout_ms,
            },
            "urls": {"enabled": True},
            "files": {
                "enabled": self.files_enabled,
                "roots": [str(root) for root in self.files_roots],
                "max_bytes": self.files_max_bytes,
            },
            "documents": {
                "enabled": True,
                "docx_adapter": self.docx_adapter,
                "pdf_adapter": self.pdf_adapter,
                "max_bytes": self.documents_max_bytes,
            },
            "env": {"enabled": self.env_enabled, "keys": list(self.env_keys)},
            "tasks": {
                "enabled": self.tasks_enabled,
                "names": sorted(self.tasks.keys()),
                "max_output_bytes": self.tasks_max_output_bytes,
            },
            "audit": {"enabled": self.audit_enabled},
            "compat_imports": self.compat_imports,
        }
