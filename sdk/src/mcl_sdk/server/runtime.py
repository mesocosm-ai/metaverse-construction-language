"""Compile/execute adapter for the standalone MCL Space reference host.

Runtime V2 contract (see ``docs/runtime-v2-contract.zh.md``):

* page and service methods live in separate namespaces, so a shared bare name
  never shadows the other side;
* a page action resolves by ``(space, route, source revision)`` and compiles the
  page on demand — it never silently falls back to the entry snapshot;
* each Space runs in ``strict``/``compat``/``legacy`` mode (``SPACE.md``
  ``runtime:`` or ``MCL_RUNTIME_MODE``); the negotiated contract version is
  ``2.1.0`` for the isolated contract and ``2.0.0`` for ``legacy``;
* v2 responses carry a state *patch* (changed roots only) plus
  ``stateRemovedKeys``; ``legacy`` keeps the pre-v2 full-state payload.
"""

from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import time
import uuid
from typing import Any, Callable, Dict, List, Optional, Tuple

from ..application.compiler.orchestrator import CompileOrchestrator, CompileRequest
from ..application.runtime.executor import ExecuteResponse, MCSExecutionRuntime, ServiceFallbackManager
from ..application.runtime.datastore import InMemoryDataStore
from ..application.compiler.page_compiler import PageArtifactCompiler
from ..domain.contract.compatibility import CompatibilityProfileRegistry
from ..domain.contract.diagnostics import DiagnosticItem, DiagnosticSeverity, DiagnosticStage
from ..domain.contract.pages import (
    ENTRY_ROUTE,
    PageRouteError,
    navigation_link_diagnostics,
    normalize_route,
)
from ..domain.contract.schema import (
    ExecutionIRMethod,
    ExecutionMode,
    LanguageType,
    MethodNamespace,
    RuntimeMode,
    SourceRange,
)
from ..domain.contract.skill import analyze_skill_flow
from ..domain.parser.flow_ir import (
    compile_flow,
    page_state_reads_from_code,
    page_state_reads_from_ir,
)
from ..domain.parser.ir_generator import IRProjector
from ..domain.parser.script_parser import ScriptBlockParser
from ..infrastructure.repository.snapshot_repo import SnapshotRepository
from ..infrastructure.capabilities import CapabilityRuntime
from .inspect import inspect_data
from .spaces import ReferenceSpace

# The inspection layer is pure text processing; both the reference host and the
# local tool share it so the page-option contract cannot drift between them.
from ..application.inspection import (
    InspectionError,
    PageInspectionContext,
    SourceDocument,
    build_page_payload,
    filter_mcs_source,
    mcs_method_filter_error,
    normalize_mcs_options,
    normalize_page_options,
    select_mcs_method_names,
)

CONTRACT_VERSION = "2.2.0"
LEGACY_CONTRACT_VERSION = "2.0.0"
SUPPORTED_CONTRACT_VERSIONS = ("2.2.0", "2.1.0", "2.0.0")
PROFILE_NAME = "strict"
DEFAULT_RUNTIME_MODE = RuntimeMode.COMPAT


class RouteResolutionError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _dump(items: Any) -> List[Dict[str, Any]]:
    dumped: List[Dict[str, Any]] = []
    for item in items or []:
        if hasattr(item, "model_dump"):
            dumped.append(item.model_dump(mode="json"))
        elif isinstance(item, dict):
            dumped.append(item)
    return dumped


def _method_name(method: Any) -> str:
    return str(getattr(method, "method_name", None) or (method or {}).get("method_name") or "")


def _method_key(method: Any) -> Tuple[str, str, str]:
    if hasattr(method, "method_name"):
        return (
            str(getattr(method, "namespace", "") or MethodNamespace.SERVICE.value),
            str(getattr(method, "route", "") or ""),
            str(method.method_name or ""),
        )
    item = method or {}
    return (
        str(item.get("namespace") or MethodNamespace.SERVICE.value),
        str(item.get("route") or ""),
        str(item.get("method_name") or ""),
    )


def _binding_target_name(method_name: str) -> Tuple[str, str]:
    """Extract ``(method, namespace)`` from a bare name or an event expression."""
    text = str(method_name or "").strip()
    if not text:
        return "", ""
    match = re.match(r"^(?:(self|mcs)\.)?([A-Za-z_]\w*)\s*\(", text)
    if match:
        owner = match.group(1) or ""
        namespace = MethodNamespace.SERVICE.value if owner == "mcs" else (MethodNamespace.PAGE.value if owner == "self" else "")
        return match.group(2), namespace
    if re.fullmatch(r"[A-Za-z_]\w*", text):
        return text, ""
    return "", ""


def normalize_structured_error(error: Any) -> Dict[str, Any]:
    """One wire shape for both host-level and executor errors.

    ``ServiceErrorObject`` serializes as ``error_code``/``error_message`` while
    the renderer and the tools read ``code``/``message``; keep both so neither
    caller has to guess.
    """
    if error is None:
        return {}
    payload = error.model_dump(mode="json") if hasattr(error, "model_dump") else dict(error or {})
    code = payload.get("code") or payload.get("error_code") or "INVOKE_FAILED"
    message = payload.get("message") or payload.get("error_message") or ""
    return {**payload, "code": str(code), "message": str(message)}


def _make_diag(
    code: str,
    severity: DiagnosticSeverity,
    message: str,
    *,
    line: int = 1,
    stage: DiagnosticStage = DiagnosticStage.COMPILATION,
) -> DiagnosticItem:
    start = max(1, int(line or 1))
    return DiagnosticItem(
        diagnostic_id=uuid.uuid4().hex,
        code=code,
        severity=severity,
        message=message,
        stage=stage,
        source_range=SourceRange(start_line=start, start_col=0, end_line=start, end_col=0),
    )


def host_default_runtime_mode() -> RuntimeMode:
    return RuntimeMode.parse(os.getenv("MCL_RUNTIME_MODE"), default=DEFAULT_RUNTIME_MODE)


def runtime_mode_for(space: Any) -> RuntimeMode:
    return RuntimeMode.parse(
        getattr(space, "runtime_mode", ""),
        default=host_default_runtime_mode(),
    )


def contract_version_for(mode: RuntimeMode) -> str:
    return LEGACY_CONTRACT_VERSION if mode == RuntimeMode.LEGACY else CONTRACT_VERSION


def is_isolated_contract(mode: RuntimeMode) -> bool:
    return mode != RuntimeMode.LEGACY


_VIEW_BINDING_RE = re.compile(r"\$([A-Za-z_][A-Za-z0-9_]*)")


def _referenced_data_roots(source: str, data_keys) -> List[str]:
    keys = {str(key) for key in (data_keys or ())}
    if not keys:
        return []
    match = re.search(r"<view>(.*?)</view>", source or "", re.DOTALL)
    if match is None:
        return sorted(keys)
    found = {item.group(1) for item in _VIEW_BINDING_RE.finditer(match.group(1))}
    return sorted(found & keys)


class ReferenceRuntime:
    """Small in-process runtime that mirrors the reference host payloads."""

    def __init__(
        self,
        capabilities: Optional[Any] = None,
        compat_imports: Optional[bool] = None,
    ) -> None:
        self.compat_imports = (
            bool(compat_imports)
            if compat_imports is not None
            else str(os.getenv("MCL_CAP_COMPAT_IMPORTS", "0")).strip().lower() in {"1", "true", "yes", "on"}
        )
        self.capabilities = capabilities if capabilities is not None else CapabilityRuntime.from_env()
        self.orchestrator = CompileOrchestrator()
        self.snapshot_repo = SnapshotRepository()
        self.executor = MCSExecutionRuntime(
            fallback_manager=ServiceFallbackManager(),
            snapshot_repo=self.snapshot_repo,
            capabilities=self.capabilities,
            compat_imports=self.compat_imports,
        )
        self.latest_snapshot: Dict[str, str] = {}
        self.route_snapshots: Dict[tuple[str, str], str] = {}
        # Per-page metadata so an invoke response can name the exact source
        # revision that served it.
        self.page_meta: Dict[tuple[str, str], Dict[str, Any]] = {}
        self.script_parser = ScriptBlockParser()
        self.page_compiler = PageArtifactCompiler(self.orchestrator)
        self.data_stores: Dict[str, InMemoryDataStore] = {}
        # Bumped whenever a route's page state is seeded/replaced.  An invoke
        # that started before the bump must not commit its page state.
        self.state_generations: Dict[str, int] = {}
        # Source-hash keyed compile cache.  ``initial_state``/data version are
        # rebuilt per request, but the expensive MCL/MCS compile only runs when
        # a source file (or the runtime mode) changes.
        self._compile_cache: Dict[str, Dict[str, Any]] = {}

    # -- generation tracking ---------------------------------------------
    def _generation(self, space: ReferenceSpace) -> int:
        return int(self.state_generations.get(space.ref.path, 0))

    def _bump_generation(self, space: ReferenceSpace) -> int:
        value = self._generation(space) + 1
        self.state_generations[space.ref.path] = value
        return value

    def runtime_info(self, space: ReferenceSpace, methods: Optional[List[Any]] = None) -> Dict[str, Any]:
        mode = runtime_mode_for(space)
        capabilities = {"structured_methods": 0, "legacy_methods": 0, "unsupported_methods": 0}
        legacy_names: List[str] = []
        unsupported_names: List[str] = []
        capability_names: set[str] = set()
        capability_methods = 0
        for method in methods or []:
            execution_mode = str(getattr(method, "execution_mode", ExecutionMode.LEGACY.value) or ExecutionMode.LEGACY.value)
            required = list(getattr(method, "required_capabilities", None) or [])
            if required:
                capability_methods += 1
                capability_names.update(str(name) for name in required)
            if execution_mode == ExecutionMode.STRUCTURED.value:
                capabilities["structured_methods"] += 1
            elif execution_mode == ExecutionMode.UNSUPPORTED.value:
                capabilities["unsupported_methods"] += 1
                unsupported_names.append(_method_name(method))
            elif getattr(method, "unsupported_reasons", None):
                capabilities["legacy_methods"] += 1
                legacy_names.append(_method_name(method))
        capabilities["legacy_names"] = sorted(set(legacy_names))
        capabilities["unsupported_names"] = sorted(set(unsupported_names))
        capabilities["capability_methods"] = capability_methods
        capabilities["capability_names"] = sorted(capability_names)
        enabled_capabilities = {}
        if self.capabilities is not None:
            enabled_capabilities = {
                name: self.capabilities.enabled(name)
                for name in ("http", "urls", "files", "documents", "env", "tasks")
            }
        return {
            "mode": mode.value,
            "contract_version": contract_version_for(mode),
            "execution": "structured" if is_isolated_contract(mode) else "exec",
            "execution_engine": str(getattr(self.executor, "engine", "tree") or "tree"),
            "syntax_version": 2,
            "compat_imports": bool(getattr(self, "compat_imports", False)),
            "state_patch": "diff" if is_isolated_contract(mode) else "full",
            "event_dispatch": "nearest" if is_isolated_contract(mode) else "bubble",
            "capabilities": capabilities,
            "capability_ports": enabled_capabilities,
        }

    # -- page artifacts ---------------------------------------------------
    def page_artifact(self, space: ReferenceSpace, route: str, *, reset_state: bool = True) -> Dict[str, Any]:
        """Compile (or serve from cache) one page and register its snapshot."""
        try:
            normalized = normalize_route(route)
        except PageRouteError as exc:
            return {"found": False, "route": route, "error": exc.code, "message": exc.message}
        mode = runtime_mode_for(space)
        contract_version = contract_version_for(mode)
        source = space.page_source(normalized)
        if not source and normalized != ENTRY_ROUTE:
            return {"found": False, "route": normalized, "error": "PAGE_NOT_FOUND", "message": "Page not found"}
        if normalized == ENTRY_ROUTE and not source:
            source = space.mcl_source or "<view>\n</view>"
        artifact = self.page_compiler.compile_page(
            route=normalized,
            source=source,
            contract_version=contract_version,
            profile_name=PROFILE_NAME,
            runtime_mode=mode.value,
        )
        diagnostics: List[Any] = list(artifact.diagnostics)
        # Register page-local script methods on a page-specific snapshot.
        page_snapshot = self.page_compiler.snapshot_for(artifact, contract_version, mode.value)
        if page_snapshot is not None:
            entry_id = self.latest_snapshot.get(space.ref.path, "")
            entry = self.snapshot_repo.get(entry_id) if entry_id else None
            if entry is None:
                # A page fetched before the entry was compiled still needs the
                # service namespace available to `mcs.*`.
                self.compile(space)
                entry_id = self.latest_snapshot.get(space.ref.path, "")
                entry = self.snapshot_repo.get(entry_id) if entry_id else None
            entry_methods = list((getattr(entry, "executable_artifacts", None) or {}).get("methods", [])) if entry else []
            service_methods = [
                method for method in entry_methods
                if str(getattr(method, "namespace", MethodNamespace.SERVICE.value) or MethodNamespace.SERVICE.value)
                == MethodNamespace.SERVICE.value
            ]
            page_methods = self._attach_script_methods(page_snapshot, normalized, mode, diagnostics)
            self._merge_methods(page_snapshot, service_methods + page_methods)
            diagnostics.extend(self._dispatch_diagnostics(page_methods, service_methods, normalized))
            self.snapshot_repo.save(page_snapshot)
            page_snapshot_id = str(page_snapshot.snapshot_id)
            self.route_snapshots[(space.ref.path, normalized)] = page_snapshot_id
            page_seed = dict(space.data) if normalized == ENTRY_ROUTE else self._seed_for_route(space, normalized)[0]
            if reset_state or page_snapshot_id not in self.executor.memory_state:
                self.executor.memory_state[page_snapshot_id] = {**artifact.initial_state, **page_seed}
                self._bump_generation(space)
            self.page_meta[(space.ref.path, normalized)] = {
                "route": normalized,
                "source_hash": str(artifact.source_hash),
                "snapshot_id": page_snapshot_id,
            }
        routes = list((space.page_index.pages if space.page_index else {}).keys()) or [ENTRY_ROUTE]
        links = navigation_link_diagnostics(source, current_route=normalized, routes=routes)
        return {
            "found": True,
            "artifact": artifact.model_dump(),
            "diagnostics": diagnostics + links,
            "runtime": self.runtime_info(space, service_methods + page_methods),
        }

    def pages(self, space: ReferenceSpace) -> Dict[str, Any]:
        index = space.page_index
        return {
            "entry": index.entry if index else ENTRY_ROUTE,
            "pages": index.summaries() if index else [],
            "diagnostics": index.diagnostics if index else [],
        }

    def compile(self, space: ReferenceSpace, route: str = ENTRY_ROUTE) -> Dict[str, Any]:
        """Compile (or reuse) the entry snapshot and seed this route's data.

        The snapshot only depends on sources and the runtime mode, so repeated
        ``runtime/start`` calls reuse it instead of recompiling the whole
        Space.  Data is merged into ``initial_state`` per call; sub-pages only
        receive the roots their view binds to.
        """
        mode = runtime_mode_for(space)
        contract_version = contract_version_for(mode)
        cache_key = self._compile_cache_key(space, mode)
        cached = self._compile_cache.get(cache_key)
        if cached is not None and self.snapshot_repo.get(cached["snapshot_id"]) is not None:
            seed, seeded_roots = self._seed_for_route(space, route)
            initial_state = {**cached["compiled_state"], **seed}
            snapshot_id = cached["snapshot_id"]
            self.latest_snapshot[space.ref.path] = snapshot_id
            self.executor.memory_state[snapshot_id] = dict(initial_state)
            self._bump_generation(space)
            payload = dict(cached["payload"])
            payload["initial_state"] = initial_state
            payload["seeded_roots"] = seeded_roots
            payload["data_keys"] = sorted(space.data.keys())
            payload["dataVersion"] = space.data_version
            payload["runtime_version"] = self._runtime_version(space, mode)
            payload["workspace_etag"] = self._source_etag(space)
            payload["snapshot_id"] = snapshot_id
            payload["runtime"] = cached["runtime"]
            return payload

        diagnostics: List[DiagnosticItem] = []
        mcl_source = space.mcl_source or "<view>\n</view>"
        mcl_snapshot = self.orchestrator.compile(CompileRequest(
            source_code=mcl_source,
            language_type=LanguageType.MCL,
            contract_version=contract_version,
            profile_name=PROFILE_NAME,
            target="default",
            runtime_mode=mode.value,
            compat_imports=self.compat_imports,
        ))
        diagnostics.extend(mcl_snapshot.diagnostics)

        service_methods: List[ExecutionIRMethod] = []
        if space.mcs_source.strip():
            mcs_snapshot = self.orchestrator.compile(CompileRequest(
                source_code=space.mcs_source,
                language_type=LanguageType.MCS,
                contract_version=contract_version,
                profile_name=PROFILE_NAME,
                target="default",
                runtime_mode=mode.value,
                compat_imports=self.compat_imports,
            ))
            diagnostics.extend(mcs_snapshot.diagnostics)
            service_methods = list((mcs_snapshot.executable_artifacts or {}).get("methods", []))
            self.snapshot_repo.save(mcs_snapshot)

        page_diag: List[Any] = list(diagnostics)
        page_methods = self._attach_script_methods(mcl_snapshot, ENTRY_ROUTE, mode, page_diag)
        self._merge_methods(mcl_snapshot, service_methods + page_methods)
        # `page_diag` accumulated the page-method flow diagnostics; merge them
        # back without duplicating the MCS diagnostics it was seeded from.
        for item in page_diag:
            if item not in diagnostics:
                diagnostics.append(item)
        diagnostics.extend(self._dispatch_diagnostics(page_methods, service_methods, ENTRY_ROUTE))
        self.snapshot_repo.save(mcl_snapshot)

        ir_node = getattr(mcl_snapshot, "ir_node", None)
        ir_tree = ir_node.model_dump(by_alias=True, exclude_none=True) if ir_node is not None else {}
        artifacts = getattr(mcl_snapshot, "render_artifacts", None)
        style = getattr(artifacts, "style", None) if artifacts is not None else None
        runtime_artifacts = getattr(artifacts, "runtime", None) if artifacts is not None else None
        compiled_state = getattr(runtime_artifacts, "page_initial_state", None) or {}
        snapshot_id = str(mcl_snapshot.snapshot_id)
        self.latest_snapshot[space.ref.path] = snapshot_id
        for key in [item for item in self.route_snapshots if item[0] == space.ref.path]:
            self.route_snapshots.pop(key, None)
        self.page_meta[(space.ref.path, ENTRY_ROUTE)] = {
            "route": ENTRY_ROUTE,
            "source_hash": hashlib.sha1(mcl_source.encode("utf-8")).hexdigest(),
            "snapshot_id": snapshot_id,
        }

        poll_manifests: List[Dict[str, Any]] = []
        try:
            parser = IRProjector(LanguageType.MCL, runtime_mode=mode.value)
            poll_manifests = [
                manifest.model_dump() if hasattr(manifest, "model_dump") else dict(manifest)
                for manifest in parser.project_poll_manifests(mcl_snapshot.ast_node)
            ]
        except Exception:
            poll_manifests = []

        routes = list((space.page_index.pages if space.page_index else {}).keys()) or [ENTRY_ROUTE]
        diagnostics.extend(navigation_link_diagnostics(mcl_source, current_route=ENTRY_ROUTE, routes=routes))

        error = ""
        if ir_node is None:
            error = "Compile failed"
        elif str(getattr(mcl_snapshot.overall_status, "value", mcl_snapshot.overall_status)) in {"failed", "cancelled"}:
            error = "Compile failed"
        method_pool = service_methods + page_methods
        runtime_info = self.runtime_info(space, method_pool)
        payload = {
            "contract_version": contract_version,
            "profile_name": PROFILE_NAME,
            "ir_tree": ir_tree,
            "style_text": getattr(style, "css_text", "") if style is not None else "",
            "page_namespace": getattr(style, "page_namespace", "") if style is not None else "",
            "diagnostics": _dump(diagnostics),
            "poll_manifests": poll_manifests,
            "entry": space.page_index.entry if space.page_index else ENTRY_ROUTE,
            "pages": space.page_index.summaries() if space.page_index else [],
            "page_diagnostics": space.page_index.diagnostics if space.page_index else [],
            "schedule_capability": {"enabled": True, "actions": ["list", "create", "pause", "resume", "delete"]},
            "render_host_config": {
                "host_type": "iframe",
                "scroll_owner": "host-document",
                "min_content_width": 0,
            },
            "render_preferences": {"page_background_color": "#ffffff"},
            "error": error,
            "runtime": runtime_info,
        }
        self._compile_cache[cache_key] = {
            "compiled_state": compiled_state,
            "snapshot_id": snapshot_id,
            "payload": payload,
            "runtime": runtime_info,
        }
        seed, seeded_roots = self._seed_for_route(space, route)
        initial_state = {**compiled_state, **seed}
        self.executor.memory_state[snapshot_id] = dict(initial_state)
        self._bump_generation(space)
        return {
            **payload,
            "initial_state": initial_state,
            "seeded_roots": seeded_roots,
            "data_keys": sorted(space.data.keys()),
            "dataVersion": space.data_version,
            "runtime_version": self._runtime_version(space, mode),
            "workspace_etag": self._source_etag(space),
            "snapshot_id": snapshot_id,
        }

    def _compile_cache_key(self, space: ReferenceSpace, mode: RuntimeMode) -> str:
        digest = hashlib.sha1()
        digest.update(mode.value.encode("utf-8"))
        digest.update(b"\0")
        digest.update(("compat_imports=1" if self.compat_imports else "compat_imports=0").encode("utf-8"))
        digest.update(b"\0")
        digest.update((space.mcl_source or "").encode("utf-8"))
        digest.update(b"\0")
        digest.update((space.mcs_source or "").encode("utf-8"))
        for name in sorted((space.pages or {}).keys()):
            digest.update(b"\0")
            digest.update(name.encode("utf-8"))
            digest.update(b"\0")
            digest.update((space.pages[name] or "").encode("utf-8"))
        return digest.hexdigest()

    def _seed_for_route(self, space: ReferenceSpace, route: str) -> tuple[Dict[str, Any], List[str]]:
        if str(os.getenv("MCL_SCOPED_SEED", "1")).strip().lower() in ("0", "false", "no", "off"):
            return dict(space.data), sorted(space.data.keys())
        if route in ("", "/"):
            source = space.mcl_source
        else:
            source = space.page_source(route)
        if not source:
            return dict(space.data), sorted(space.data.keys())
        roots = _referenced_data_roots(source, space.data.keys())
        return ({key: space.data[key] for key in roots if key in space.data}, roots)

    def _ensure_route_snapshot(self, space: ReferenceSpace, route: str, *, require_page: bool = True) -> str:
        """Resolve the snapshot for one route, compiling the page on demand.

        A page action never falls back to the entry snapshot: an unopened page
        is compiled here, and a missing/broken page is a stable error instead
        of silently running the wrong page's methods.  A *service* call does
        not need a page: when the route is missing it runs against the entry
        snapshot while the sandbox still reports the requested route.
        """
        try:
            normalized = normalize_route(route)
        except PageRouteError as exc:
            if not require_page:
                return self._entry_snapshot(space)
            raise RouteResolutionError(exc.code, exc.message) from exc
        if normalized == ENTRY_ROUTE:
            return self._entry_snapshot(space)
        existing = self.route_snapshots.get((space.ref.path, normalized), "")
        if existing and self.snapshot_repo.get(existing) is not None:
            return existing
        payload = self.page_artifact(space, normalized, reset_state=False)
        if not payload.get("found"):
            if not require_page:
                return self._entry_snapshot(space)
            raise RouteResolutionError(
                str(payload.get("error") or "PAGE_NOT_FOUND"),
                str(payload.get("message") or "Page not found"),
            )
        snapshot_id = self.route_snapshots.get((space.ref.path, normalized), "")
        if not snapshot_id:
            if not require_page:
                return self._entry_snapshot(space)
            raise RouteResolutionError("PAGE_COMPILE_FAILED", f"Page {normalized} did not produce a snapshot.")
        return snapshot_id

    def _namespace_for(self, snapshot_id: str, method_name: str, route: str) -> str:
        """Pick page vs service for a channel that carries both."""
        target, preferred = _binding_target_name(method_name)
        if not target:
            return MethodNamespace.PAGE.value
        if preferred:
            return preferred
        snapshot = self.snapshot_repo.get(snapshot_id)
        index = self.executor._get_method_index(snapshot) if snapshot is not None else {}
        normalized_route = normalize_route(route)
        if ("page", normalized_route, target) in index or ("page", "", target) in index:
            return MethodNamespace.PAGE.value
        if ("service", "", target) in index:
            return MethodNamespace.SERVICE.value
        return MethodNamespace.PAGE.value

    def _entry_snapshot(self, space: ReferenceSpace) -> str:
        snapshot_id = self.latest_snapshot.get(space.ref.path, "")
        if not snapshot_id:
            self.compile(space)
            snapshot_id = self.latest_snapshot.get(space.ref.path, "")
        if not snapshot_id:
            raise RouteResolutionError("SNAPSHOT_NOT_FOUND", "No compiled snapshot is available.")
        return snapshot_id

    def execute(
        self,
        space: ReferenceSpace,
        *,
        method_name: str,
        args: Dict[str, Any],
        snapshot_id: str = "",
        expected_data_version: Optional[int] = None,
        state_callback: Optional[Callable[[str, Any, bool], None]] = None,
        component_context_map: Optional[Dict[str, Any]] = None,
        route: str = ENTRY_ROUTE,
        route_query: Optional[Dict[str, Any]] = None,
        namespace: str = "auto",
        initiator_session_id: str = "",
    ) -> Dict[str, Any]:
        mode = runtime_mode_for(space)
        isolated = is_isolated_contract(mode)
        try:
            normalized_route = normalize_route(route)
        except PageRouteError as exc:
            if namespace == MethodNamespace.PAGE.value:
                return self._error(exc.code, exc.message, route=route, mode=mode)
            normalized_route = ENTRY_ROUTE
        # ``auto`` is used by the renderer channel, which carries both page
        # actions and direct service calls: prefer the page namespace and only
        # dispatch service when the page has no such method.
        auto_namespace = str(namespace or "auto") == "auto"
        require_page = (not auto_namespace) and str(namespace) == MethodNamespace.PAGE.value
        try:
            resolved = self._ensure_route_snapshot(space, normalized_route, require_page=require_page or auto_namespace)
        except RouteResolutionError as exc:
            if not auto_namespace and str(namespace) == MethodNamespace.PAGE.value:
                return self._error(exc.code, exc.message, route=normalized_route, mode=mode)
            try:
                resolved = self._entry_snapshot(space)
            except RouteResolutionError as fallback_exc:
                return self._error(fallback_exc.code, fallback_exc.message, route=normalized_route, mode=mode)
        if auto_namespace:
            namespace = self._namespace_for(resolved, method_name, normalized_route)
        generation = self._generation(space)
        invocation_id = uuid.uuid4().hex
        started = time.perf_counter()
        response: ExecuteResponse = self.executor.execute(
            resolved,
            method_name,
            dict(args or {}),
            space_data=dict(space.data),
            execution_context={
                "space_id": space.ref.path,
                "task_id": "",
                "component_context_map": dict(component_context_map or {}),
                "invocation_id": invocation_id,
                # The host session that launched this invocation.
                # `trigger_agent_session` forwards it so a triggered agent
                # session joins the same workspace.
                "initiator_session_id": str(initiator_session_id or ""),
            },
            state_callback=state_callback,
            full_space_data=False,
            data_store=self.data_stores.setdefault(space.ref.path, InMemoryDataStore()),
            route={"path": normalized_route, "query": dict(route_query or {})},
            namespace=namespace,
            is_current=lambda: self._generation(space) == generation,
        )
        duration_ms = round((time.perf_counter() - started) * 1000.0, 3)
        if response.is_success:
            root_dirty = bool(response.space_data_patch or response.removed_roots)
            next_version = space.data_version + (1 if root_dirty else 0)
            page_meta = self.page_meta.get((space.ref.path, normalized_route), {})
            payload: Dict[str, Any] = {
                "isSuccess": True,
                "isPersisted": root_dirty,
                "dataPatch": dict(response.space_data_patch or {}),
                "dataRemovedRoots": list(response.removed_roots or []),
                "spaceDataPatch": dict(response.space_data_patch or {}),
                "recordChanges": list(response.record_changes or []),
                "touchedCollections": list(response.touched_collections or []),
                "removedRoots": list(response.removed_roots or []),
                "dataVersion": next_version,
                "shouldReloadRuntime": False,
                "fallbackActionList": _dump(response.fallback_actions),
                "clientActionList": list(response.client_actions or []),
                "methodReturnData": response.method_return_data,
            }
            if isolated and method_name == "get_state":
                # ``get_state`` is a host-level state read, not a page method.
                payload["returnData"] = dict(response.return_data or {})
                payload["statePatch"] = {}
                payload["route"] = normalized_route
                return payload
            if isolated:
                payload["returnData"] = response.method_return_data
                payload["statePatch"] = dict(response.state_patch or {})
                payload["stateRemovedKeys"] = list(response.state_removed_keys or [])
                payload["stateVersion"] = int(response.state_version or 0)
                payload["stale"] = bool(response.stale)
                payload["route"] = normalized_route
                payload["page"] = {
                    "route": normalized_route,
                    "source_hash": str(page_meta.get("source_hash") or ""),
                    "snapshot_id": str(page_meta.get("snapshot_id") or resolved),
                }
                payload["invocation"] = {
                    "id": invocation_id,
                    "namespace": response.namespace,
                    "method": method_name,
                    "execution_mode": response.execution_mode,
                    "legacy_reason": response.legacy_reason,
                    "engine": response.engine,
                    "duration_ms": duration_ms,
                }
                payload["runtimeContract"] = {
                    "version": contract_version_for(mode),
                    "mode": mode.value,
                    "state_patch": "diff",
                    "event_dispatch": "nearest",
                    "execution": response.execution_mode,
                }
            else:
                payload["returnData"] = dict(response.return_data or {})
                payload["statePatch"] = dict(response.return_data or {})
            if str(os.getenv("MCL_PROFILE", "")).strip().lower() in {"1", "true", "yes", "on"}:
                payload["timings"] = {**dict(response.timings or {}), "invoke_ms": duration_ms}
            return payload
        error = response.structured_error
        error_payload: Dict[str, Any] = {
            "isSuccess": False,
            "returnData": {},
            "structuredError": normalize_structured_error(error),
            "fallbackActionList": _dump(response.fallback_actions),
            "clientActionList": list(response.client_actions or []),
            "isPersisted": False,
        }
        if isolated:
            error_payload["route"] = normalized_route
            error_payload["invocation"] = {
                "id": invocation_id,
                "namespace": namespace,
                "method": method_name,
                "duration_ms": duration_ms,
            }
        return error_payload

    # -- method projection ------------------------------------------------
    def _attach_script_methods(
        self,
        snapshot: Any,
        route: str,
        mode: RuntimeMode,
        diagnostics: Optional[List[Any]] = None,
    ) -> List[ExecutionIRMethod]:
        ast_node = getattr(snapshot, "ast_node", None)
        code = ""
        if ast_node is not None:
            for child in getattr(ast_node, "children", []):
                if getattr(child, "node_type", None) == "script":
                    code = child.properties.get("code", "")
                    break
        if not code:
            return []
        script_ast = self.script_parser.parse(code)
        profile = CompatibilityProfileRegistry.get_profile(PROFILE_NAME)
        normalized_route = normalize_route(route)
        methods: List[ExecutionIRMethod] = []
        for method_name, script_method in script_ast.methods.items():
            analysis = analyze_skill_flow(script_method.flowCode, profile, "MCL")
            method = ExecutionIRMethod(
                method_name=method_name,
                input_contract=script_method.metadata.get("input", {}),
                return_contract=script_method.metadata.get("return", {}),
                flow_steps=[{"type": "raw_code", "code": analysis.normalized_code}],
                fallback_policies=[],
                bridge_tags=analysis.bridge_tags,
                namespace=MethodNamespace.PAGE.value,
                route=normalized_route,
            )
            self._apply_execution_mode(method, analysis.normalized_code, mode, diagnostics)
            methods.append(method)
        return methods

    def _apply_execution_mode(
        self,
        method: ExecutionIRMethod,
        normalized_code: str,
        mode: RuntimeMode,
        diagnostics: Optional[List[Any]],
    ) -> None:
        if mode == RuntimeMode.LEGACY:
            method.execution_mode = ExecutionMode.LEGACY.value
            method.page_state_reads = page_state_reads_from_code(normalized_code)
            return
        flow = compile_flow(
            normalized_code,
            inputs=method.input_contract,
            compat_imports=self.compat_imports,
        )
        if flow.supported:
            method.execution_mode = ExecutionMode.STRUCTURED.value
            method.structured_ir = flow.ir
            method.page_state_reads = page_state_reads_from_ir(flow.ir)
            method.required_capabilities = list(flow.capabilities)
            if flow.capabilities and diagnostics is not None:
                diagnostics.append(
                    _make_diag(
                        "MCS-CAP-001",
                        DiagnosticSeverity.INFORMATION,
                        f"{method.method_name}: 使用能力端口 {', '.join(flow.capabilities)}（未配置时运行期返回 CAPABILITY_UNAVAILABLE）",
                        line=1,
                    )
                )
            return
        method.unsupported_reasons = list(flow.reasons)
        method.required_capabilities = list(flow.capabilities)
        method.page_state_reads = page_state_reads_from_code(normalized_code)
        if mode == RuntimeMode.STRICT:
            method.execution_mode = ExecutionMode.UNSUPPORTED.value
            severity = DiagnosticSeverity.ERROR
        else:
            method.execution_mode = ExecutionMode.LEGACY.value
            severity = DiagnosticSeverity.INFORMATION
        for reason in flow.reasons:
            if diagnostics is not None:
                diagnostics.append(
                    _make_diag(
                        str(reason.get("code") or "MCS-FLOW-001"),
                        severity,
                        f"{method.method_name}: {reason.get('message')}",
                        line=int(reason.get("line") or 1),
                    )
                )

    def _merge_methods(self, snapshot: Any, methods: List[Any]) -> None:
        """Merge page and service methods without letting one shadow the other."""
        existing = list((getattr(snapshot, "executable_artifacts", None) or {}).get("methods", []))
        merged: Dict[Tuple[str, str, str], Any] = {}
        for method in existing + list(methods or []):
            key = _method_key(method)
            if key[2]:
                merged[key] = method
        snapshot.executable_artifacts = {"methods": list(merged.values())}

    def _dispatch_diagnostics(
        self,
        page_methods: List[ExecutionIRMethod],
        service_methods: List[Any],
        route: str,
    ) -> List[DiagnosticItem]:
        """Static checks for the page/service namespace boundary."""
        diagnostics: List[DiagnosticItem] = []
        page_names = {str(method.method_name) for method in page_methods}
        service_names = {_method_name(method) for method in service_methods if _method_name(method)}
        for name in sorted(page_names & service_names):
            diagnostics.append(
                _make_diag(
                    "MCL-DISPATCH-001",
                    DiagnosticSeverity.WARNING,
                    f"页面方法 `{name}` 与服务方法同名：页面内用 self.{name}(...) 调页面，mcs.{name}(...) 调服务",
                    line=1,
                )
            )
        for method in page_methods:
            code = str((method.flow_steps or [{}])[0].get("code") or "")
            if not code:
                continue
            try:
                parsed = ast.parse("async def __f__():\n" + "\n".join(f"    {line}" for line in code.splitlines()))
            except SyntaxError:
                continue
            for node in ast.walk(parsed):
                if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                    continue
                owner = node.func.value
                target = str(node.func.attr or "")
                line = int(getattr(node, "lineno", 1)) - 1
                if isinstance(owner, ast.Name) and owner.id == "self":
                    if target == "call":
                        first = node.args[0] if node.args else None
                        called = first.value if isinstance(first, ast.Constant) and isinstance(first.value, str) else ""
                        if called and called in page_names and called not in service_names:
                            diagnostics.append(
                                _make_diag(
                                    "MCL-DISPATCH-003",
                                    DiagnosticSeverity.ERROR,
                                    f"`self.call(\"{called}\")` 只能调用服务方法；`{called}` 是页面方法，请用 self.{called}(...)",
                                    line=line,
                                )
                            )
                        continue
                    if target in service_names and target not in page_names:
                        diagnostics.append(
                            _make_diag(
                                "MCL-DISPATCH-002",
                                DiagnosticSeverity.ERROR,
                                f"`self.{target}(...)` 只能调用页面方法；`{target}` 是服务方法，请用 mcs.{target}(...)",
                                line=line,
                            )
                        )
                if isinstance(owner, ast.Name) and owner.id == "mcs":
                    if target in page_names and target not in service_names:
                        diagnostics.append(
                            _make_diag(
                                "MCL-DISPATCH-003",
                                DiagnosticSeverity.ERROR,
                                f"`mcs.{target}(...)` 只能调用服务方法；`{target}` 是页面方法，请用 self.{target}(...)",
                                line=line,
                            )
                        )
        return diagnostics

    def method_signatures(self, space: ReferenceSpace) -> Dict[str, Any]:
        """Compile MCS for inspection only; never replaces the live snapshot."""
        if not (space.mcs_source or "").strip():
            return {"methods": [], "diagnostics": []}
        mode = runtime_mode_for(space)
        snapshot = self.orchestrator.compile(CompileRequest(
            source_code=space.mcs_source,
            language_type=LanguageType.MCS,
            contract_version=contract_version_for(mode),
            profile_name=PROFILE_NAME,
            target="mcs-inspect",
            runtime_mode=mode.value,
            compat_imports=self.compat_imports,
        ))
        methods = (getattr(snapshot, "executable_artifacts", None) or {}).get("methods", [])
        return {
            "methods": [
                {
                    "name": _method_name(method),
                    "namespace": getattr(method, "namespace", MethodNamespace.SERVICE.value),
                    "execution_mode": getattr(method, "execution_mode", ExecutionMode.LEGACY.value),
                    "unsupported_reasons": list(getattr(method, "unsupported_reasons", []) or []),
                    "input": dict(getattr(method, "input_contract", None) or {}),
                    "return": dict(getattr(method, "return_contract", None) or {}),
                }
                for method in methods
            ],
            "diagnostics": _dump(getattr(snapshot, "diagnostics", [])),
            "runtime": self.runtime_info(space, methods),
        }

    def inspect_data(
        self,
        space: ReferenceSpace,
        *,
        mode: str,
        data_options: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        store = self.data_stores.get(space.ref.path)
        return inspect_data(space.data, store, mode, dict(data_options or {}))

    def inspect(
        self,
        space: ReferenceSpace,
        *,
        targets: List[str],
        mode: str = "ACCESS",
        data_options: Optional[Dict[str, Any]] = None,
        page_options: Optional[Dict[str, Any]] = None,
        mcs_options: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Return Space structure without values unless a data query is explicit."""
        keys = {str(target).strip().lower() for target in (targets or [])}
        result: Dict[str, Any] = {}
        if "mcl" in keys:
            index = space.page_index
            requested = str((page_options or {}).get("page") or "").strip()
            page: Optional[Dict[str, Any]] = None
            if requested:
                try:
                    route = normalize_route(requested if requested.startswith("/") else "/" + requested)
                except PageRouteError as exc:
                    page = {"status": "error", "code": str(getattr(exc, "code", "ROUTE_INVALID")), "message": str(exc)}
                else:
                    source = space.page_source(route)
                    if not source:
                        page = {"status": "error", "code": "PAGE_NOT_FOUND", "route": route}
                    elif mode == "DEVELOPMENT":
                        page = self._inspect_page(route=route, source=source, page_options=page_options)
                    else:
                        page = {
                            "status": "ok",
                            "route": route,
                            "totalLines": len(source.split("\n")),
                            "note": "Source is hidden in ACCESS mode; use DEVELOPMENT.",
                        }
            mcl: Dict[str, Any] = {
                "entry": index.entry if index else ENTRY_ROUTE,
                "pages": index.summaries() if index else [],
                "page": page,
                "runtime_snapshot_id": self.latest_snapshot.get(space.ref.path, ""),
                "runtime": self.runtime_info(space),
            }
            if mode == "DEVELOPMENT":
                mcl["source_code"] = space.mcl_source
            result["mcl"] = mcl
        if "mcs" in keys:
            mcs = self.method_signatures(space)
            normalized_mcs = normalize_mcs_options(mcs_options)
            if normalized_mcs:
                available = [str(item.get("name") or "") for item in mcs.get("methods", [])]
                selected, missing = select_mcs_method_names(available, normalized_mcs)
                if missing or (not selected and available):
                    result["mcs"] = mcs_method_filter_error(available, missing, normalized_mcs)
                    if "data" in keys:
                        result["data"] = self.inspect_data(space, mode=mode, data_options=data_options)
                    return result
                mcs["methods"] = [
                    item for item in mcs.get("methods", [])
                    if str(item.get("name") or "") in set(selected)
                ]
                if mode == "DEVELOPMENT":
                    filtered, _absent = filter_mcs_source(space.mcs_source, selected)
                    mcs["source_code"] = filtered
            if mode == "DEVELOPMENT":
                mcs.setdefault("source_code", space.mcs_source)
            result["mcs"] = mcs
        if "data" in keys:
            result["data"] = self.inspect_data(space, mode=mode, data_options=data_options)
        return result

    def _inspect_page(
        self,
        *,
        route: str,
        source: str,
        page_options: Optional[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """Run the shared page-inspection contract for the reference host."""
        options = normalize_page_options(page_options)
        options.pop("page", None)
        document = SourceDocument(source)
        context = PageInspectionContext(route=route, path=route, etag=document.etag)
        try:
            payload = build_page_payload(document, options, context=context)
        except InspectionError as exc:
            return {"status": "error", "route": route, **exc.to_payload()}
        payload.setdefault("route", route)
        return payload

    def diagnostics(self, space: ReferenceSpace) -> Dict[str, Any]:
        snapshot_id = self.latest_snapshot.get(space.ref.path, "")
        snapshot = self.snapshot_repo.get(snapshot_id)
        return {
            "found": snapshot is not None,
            "snapshot_id": snapshot_id,
            "diagnostics": _dump(snapshot.diagnostics) if snapshot is not None else [],
            "error": "" if snapshot is not None else "SNAPSHOT_NOT_FOUND",
            "runtime": self.runtime_info(space),
        }

    @staticmethod
    def _source_etag(space: ReferenceSpace) -> str:
        digest = hashlib.sha256()
        digest.update((space.mcl_source or "").encode("utf-8"))
        digest.update(b"\0")
        digest.update((space.mcs_source or "").encode("utf-8"))
        return digest.hexdigest()

    def _runtime_version(self, space: ReferenceSpace, mode: RuntimeMode) -> str:
        payload = json.dumps({
            "contract_version": contract_version_for(mode),
            "mode": mode.value,
            "mcl": hashlib.sha1((space.mcl_source or "").encode("utf-8")).hexdigest(),
            "mcs": hashlib.sha1((space.mcs_source or "").encode("utf-8")).hexdigest(),
            "data_version": int(space.data_version),
        }, sort_keys=True)
        return hashlib.sha1(payload.encode("utf-8")).hexdigest()

    @staticmethod
    def _error(
        code: str,
        message: str,
        *,
        route: str = "",
        mode: RuntimeMode = DEFAULT_RUNTIME_MODE,
    ) -> Dict[str, Any]:
        payload = {
            "isSuccess": False,
            "returnData": {},
            "structuredError": {"code": code, "message": message, "isRetryable": False},
            "fallbackActionList": [],
            "clientActionList": [],
            "isPersisted": False,
        }
        if route and is_isolated_contract(mode):
            payload["route"] = route
        return payload
