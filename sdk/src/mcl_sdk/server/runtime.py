"""Compile/execute adapter for the standalone MCL Space reference host."""

from __future__ import annotations

import hashlib
import json
import os
import re
from typing import Any, Callable, Dict, List, Optional

from ..application.compiler.orchestrator import CompileOrchestrator, CompileRequest
from ..application.runtime.executor import ExecuteResponse, MCSExecutionRuntime, ServiceFallbackManager
from ..application.runtime.datastore import InMemoryDataStore
from ..application.compiler.page_compiler import PageArtifactCompiler
from ..domain.contract.compatibility import CompatibilityProfileRegistry
from ..domain.contract.pages import (
    ENTRY_ROUTE,
    PageRouteError,
    navigation_link_diagnostics,
    normalize_route,
)
from ..domain.contract.schema import ExecutionIRMethod, LanguageType
from ..domain.contract.skill import analyze_skill_flow
from ..domain.parser.ir_generator import IRProjector
from ..domain.parser.script_parser import ScriptBlockParser
from ..infrastructure.repository.snapshot_repo import SnapshotRepository
from .inspect import inspect_data
from .spaces import ReferenceSpace

CONTRACT_VERSION = "2.0.0"
PROFILE_NAME = "strict"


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
    """Small in-process runtime that mirrors the a host Space runtime payloads."""

    def __init__(self) -> None:
        self.orchestrator = CompileOrchestrator()
        self.snapshot_repo = SnapshotRepository()
        self.executor = MCSExecutionRuntime(
            fallback_manager=ServiceFallbackManager(),
            snapshot_repo=self.snapshot_repo,
        )
        self.latest_snapshot: Dict[str, str] = {}
        self.route_snapshots: Dict[tuple[str, str], str] = {}
        self.script_parser = ScriptBlockParser()
        self.page_compiler = PageArtifactCompiler(self.orchestrator)
        self.data_stores: Dict[str, InMemoryDataStore] = {}
        # Source-hash keyed compile cache.  ``initial_state``/data version are
        # rebuilt per request, but the expensive MCL/MCS compile only runs when
        # a source file changes.
        self._compile_cache: Dict[str, Dict[str, Any]] = {}

    def page_artifact(self, space: ReferenceSpace, route: str) -> Dict[str, Any]:
        """Compile (or serve from cache) one page of a Space."""
        try:
            normalized = normalize_route(route)
        except PageRouteError as exc:
            return {"found": False, "route": route, "error": exc.code, "message": exc.message}
        source = space.page_source(normalized)
        if not source and normalized != ENTRY_ROUTE:
            return {"found": False, "route": normalized, "error": "PAGE_NOT_FOUND", "message": "Page not found"}
        if normalized == ENTRY_ROUTE and not source:
            source = space.mcl_source or "<view>\n</view>"
        artifact = self.page_compiler.compile_page(
            route=normalized,
            source=source,
            contract_version=CONTRACT_VERSION,
            profile_name=PROFILE_NAME,
        )
        # Register page-local script methods on a page-specific snapshot.
        # Without this the entry snapshot executes sub-page actions and every
        # page-local method fails with METHOD_NOT_FOUND.
        page_snapshot = self.page_compiler.snapshot_for(artifact, CONTRACT_VERSION)
        if page_snapshot is not None:
            entry_id = self.latest_snapshot.get(space.ref.path, "")
            entry = self.snapshot_repo.get(entry_id) if entry_id else None
            if entry is not None:
                self._merge_methods(page_snapshot, (getattr(entry, "executable_artifacts", None) or {}).get("methods", []))
            self._attach_script_methods(page_snapshot)
            self.snapshot_repo.save(page_snapshot)
            page_snapshot_id = str(page_snapshot.snapshot_id)
            self.route_snapshots[(space.ref.path, normalized)] = page_snapshot_id
            if normalized == ENTRY_ROUTE:
                page_seed = dict(space.data)
            else:
                page_seed = self._seed_for_route(space, normalized)[0]
            self.executor.memory_state[page_snapshot_id] = {**artifact.initial_state, **page_seed}
        routes = list((space.page_index.pages if space.page_index else {}).keys()) or [ENTRY_ROUTE]
        links = navigation_link_diagnostics(source, current_route=normalized, routes=routes)
        return {"found": True, "artifact": artifact.model_dump(), "diagnostics": list(artifact.diagnostics) + links}

    def pages(self, space: ReferenceSpace) -> Dict[str, Any]:
        index = space.page_index
        return {
            "entry": index.entry if index else ENTRY_ROUTE,
            "pages": index.summaries() if index else [],
            "diagnostics": index.diagnostics if index else [],
        }

    def compile(self, space: ReferenceSpace, route: str = ENTRY_ROUTE) -> Dict[str, Any]:
        """Compile (or reuse) the entry snapshot and seed this route's data.

        The snapshot only depends on sources, so repeated ``runtime/start``
        calls (including every page switch in the host panel) reuse it instead of
        recompiling the whole Space.  Data is merged into ``initial_state`` per
        call; sub-pages only receive the roots their view binds to.
        """
        cache_key = self._compile_cache_key(space)
        cached = self._compile_cache.get(cache_key)
        if cached is not None and self.snapshot_repo.get(cached["snapshot_id"]) is not None:
            seed, seeded_roots = self._seed_for_route(space, route)
            initial_state = {**cached["compiled_state"], **seed}
            snapshot_id = cached["snapshot_id"]
            self.latest_snapshot[space.ref.path] = snapshot_id
            self.executor.memory_state[snapshot_id] = dict(initial_state)
            payload = dict(cached["payload"])
            payload["initial_state"] = initial_state
            payload["seeded_roots"] = seeded_roots
            payload["data_keys"] = sorted(space.data.keys())
            payload["dataVersion"] = space.data_version
            payload["runtime_version"] = self._runtime_version(space)
            payload["workspace_etag"] = self._source_etag(space)
            payload["snapshot_id"] = snapshot_id
            return payload

        diagnostics: List[Dict[str, Any]] = []
        mcl_source = space.mcl_source or "<view>\n</view>"
        mcl_snapshot = self.orchestrator.compile(CompileRequest(
            source_code=mcl_source,
            language_type=LanguageType.MCL,
            contract_version=CONTRACT_VERSION,
            profile_name=PROFILE_NAME,
            target="default",
        ))
        diagnostics.extend(_dump(mcl_snapshot.diagnostics))

        if space.mcs_source.strip():
            mcs_snapshot = self.orchestrator.compile(CompileRequest(
                source_code=space.mcs_source,
                language_type=LanguageType.MCS,
                contract_version=CONTRACT_VERSION,
                profile_name=PROFILE_NAME,
                target="default",
            ))
            diagnostics.extend(_dump(mcs_snapshot.diagnostics))
            self._merge_methods(mcl_snapshot, (mcs_snapshot.executable_artifacts or {}).get("methods", []))
            self.snapshot_repo.save(mcs_snapshot)

        self._attach_script_methods(mcl_snapshot)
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

        poll_manifests: List[Dict[str, Any]] = []
        try:
            parser = IRProjector(LanguageType.MCL)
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
        payload = {
            "contract_version": CONTRACT_VERSION,
            "profile_name": PROFILE_NAME,
            "ir_tree": ir_tree,
            "style_text": getattr(style, "css_text", "") if style is not None else "",
            "page_namespace": getattr(style, "page_namespace", "") if style is not None else "",
            "diagnostics": diagnostics,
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
        }
        self._compile_cache[cache_key] = {
            "compiled_state": compiled_state,
            "snapshot_id": snapshot_id,
            "payload": payload,
        }
        seed, seeded_roots = self._seed_for_route(space, route)
        initial_state = {**compiled_state, **seed}
        self.executor.memory_state[snapshot_id] = dict(initial_state)
        return {
            **payload,
            "initial_state": initial_state,
            "seeded_roots": seeded_roots,
            "data_keys": sorted(space.data.keys()),
            "dataVersion": space.data_version,
            "runtime_version": self._runtime_version(space),
            "workspace_etag": self._source_etag(space),
            "snapshot_id": snapshot_id,
        }

    def _compile_cache_key(self, space: ReferenceSpace) -> str:
        digest = hashlib.sha1()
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
    ) -> Dict[str, Any]:
        try:
            normalized_route = normalize_route(route)
        except PageRouteError:
            normalized_route = ENTRY_ROUTE
        resolved = self.route_snapshots.get((space.ref.path, normalized_route)) or snapshot_id or self.latest_snapshot.get(space.ref.path, "")
        if not resolved:
            return self._error("SNAPSHOT_NOT_FOUND", "No compiled snapshot is available.")
        response: ExecuteResponse = self.executor.execute(
            resolved,
            method_name,
            dict(args or {}),
            space_data=dict(space.data),
            execution_context={
                "space_id": space.ref.path,
                "task_id": "",
                "component_context_map": dict(component_context_map or {}),
            },
            state_callback=state_callback,
            full_space_data=False,
            data_store=self.data_stores.setdefault(space.ref.path, InMemoryDataStore()),
            route={"path": normalized_route, "query": dict(route_query or {})},
        )
        if response.is_success:
            root_dirty = bool(response.space_data_patch or response.removed_roots)
            next_version = space.data_version + (1 if root_dirty else 0)
            return {
                "isSuccess": True,
                "returnData": dict(response.return_data or {}),
                "methodReturnData": response.method_return_data,
                "dataPatch": dict(response.space_data_patch or {}),
                "dataRemovedRoots": list(response.removed_roots or []),
                "spaceDataPatch": dict(response.space_data_patch or {}),
                "recordChanges": list(response.record_changes or []),
                "touchedCollections": list(response.touched_collections or []),
                "removedRoots": list(response.removed_roots or []),
                "isPersisted": root_dirty,
                "dataVersion": next_version,
                "shouldReloadRuntime": False,
                "fallbackActionList": _dump(response.fallback_actions),
                "clientActionList": list(response.client_actions or []),
                "statePatch": dict(response.return_data or {}),
            }
        error = response.structured_error
        return {
            "isSuccess": False,
            "returnData": {},
            "structuredError": error.model_dump(mode="json") if hasattr(error, "model_dump") else (error or {}),
            "fallbackActionList": _dump(response.fallback_actions),
            "clientActionList": list(response.client_actions or []),
            "isPersisted": False,
        }

    def method_signatures(self, space: ReferenceSpace) -> Dict[str, Any]:
        """Compile MCS for inspection only; never replaces the live snapshot."""
        if not (space.mcs_source or "").strip():
            return {"methods": [], "diagnostics": []}
        snapshot = self.orchestrator.compile(CompileRequest(
            source_code=space.mcs_source,
            language_type=LanguageType.MCS,
            contract_version=CONTRACT_VERSION,
            profile_name=PROFILE_NAME,
            target="mcs-inspect",
        ))
        methods = (getattr(snapshot, "executable_artifacts", None) or {}).get("methods", [])
        return {
            "methods": [
                {
                    "name": _method_name(method),
                    "input": dict(getattr(method, "input_contract", None) or {}),
                    "return": dict(getattr(method, "return_contract", None) or {}),
                }
                for method in methods
            ],
            "diagnostics": _dump(getattr(snapshot, "diagnostics", [])),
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
                    if mode == "DEVELOPMENT":
                        source = space.page_source(route)
                        page = (
                            {"route": route, "source_code": source}
                            if source
                            else {"status": "error", "code": "PAGE_NOT_FOUND", "route": route}
                        )
                    else:
                        source = space.page_source(route)
                        page = (
                            {"route": route, "note": "Source is hidden in ACCESS mode; use DEVELOPMENT."}
                            if source
                            else {"status": "error", "code": "PAGE_NOT_FOUND", "route": route}
                        )
            mcl: Dict[str, Any] = {
                "entry": index.entry if index else ENTRY_ROUTE,
                "pages": index.summaries() if index else [],
                "page": page,
                "runtime_snapshot_id": self.latest_snapshot.get(space.ref.path, ""),
            }
            if mode == "DEVELOPMENT":
                mcl["source_code"] = space.mcl_source
            result["mcl"] = mcl
        if "mcs" in keys:
            mcs = self.method_signatures(space)
            if mode == "DEVELOPMENT":
                mcs["source_code"] = space.mcs_source
            result["mcs"] = mcs
        if "data" in keys:
            result["data"] = self.inspect_data(space, mode=mode, data_options=data_options)
        return result

    def diagnostics(self, space: ReferenceSpace) -> Dict[str, Any]:
        snapshot_id = self.latest_snapshot.get(space.ref.path, "")
        snapshot = self.snapshot_repo.get(snapshot_id)
        return {
            "found": snapshot is not None,
            "snapshot_id": snapshot_id,
            "diagnostics": _dump(snapshot.diagnostics) if snapshot is not None else [],
            "error": "" if snapshot is not None else "SNAPSHOT_NOT_FOUND",
        }

    def _merge_methods(self, snapshot: Any, methods: List[Any]) -> None:
        existing = list((getattr(snapshot, "executable_artifacts", None) or {}).get("methods", []))
        merged = {_method_name(method): method for method in existing}
        for method in methods:
            name = _method_name(method)
            if name:
                merged[name] = method
        snapshot.executable_artifacts = {"methods": list(merged.values())}

    def _attach_script_methods(self, snapshot: Any) -> None:
        ast_node = getattr(snapshot, "ast_node", None)
        code = ""
        if ast_node is not None:
            for child in getattr(ast_node, "children", []):
                if getattr(child, "node_type", None) == "script":
                    code = child.properties.get("code", "")
                    break
        if not code:
            return
        script_ast = self.script_parser.parse(code)
        profile = CompatibilityProfileRegistry.get_profile(PROFILE_NAME)
        methods: List[ExecutionIRMethod] = []
        for method_name, script_method in script_ast.methods.items():
            analysis = analyze_skill_flow(script_method.flowCode, profile, "MCL")
            methods.append(ExecutionIRMethod(
                method_name=method_name,
                input_contract=script_method.metadata.get("input", {}),
                return_contract=script_method.metadata.get("return", {}),
                flow_steps=[{"type": "raw_code", "code": analysis.normalized_code}],
                fallback_policies=[],
                bridge_tags=analysis.bridge_tags,
            ))
        self._merge_methods(snapshot, methods)

    @staticmethod
    def _source_etag(space: ReferenceSpace) -> str:
        digest = hashlib.sha256()
        digest.update((space.mcl_source or "").encode("utf-8"))
        digest.update(b"\0")
        digest.update((space.mcs_source or "").encode("utf-8"))
        return digest.hexdigest()

    def _runtime_version(self, space: ReferenceSpace) -> str:
        payload = json.dumps({
            "contract_version": CONTRACT_VERSION,
            "mcl": hashlib.sha1((space.mcl_source or "").encode("utf-8")).hexdigest(),
            "mcs": hashlib.sha1((space.mcs_source or "").encode("utf-8")).hexdigest(),
            "data_version": int(space.data_version),
        }, sort_keys=True)
        return hashlib.sha1(payload.encode("utf-8")).hexdigest()

    @staticmethod
    def _error(code: str, message: str) -> Dict[str, Any]:
        return {
            "isSuccess": False,
            "returnData": {},
            "structuredError": {"code": code, "message": message, "isRetryable": False},
            "fallbackActionList": [],
            "clientActionList": [],
            "isPersisted": False,
        }
