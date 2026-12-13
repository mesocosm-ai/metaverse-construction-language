"""Per-page compile artifacts for multi-page Spaces.

A Space snapshot keeps one derived page index and one artifact per page.  Each
artifact is compiled independently from a single ``.mcl`` source, so switching
pages never recompiles the whole Space, and an unchanged source is served from
the artifact cache keyed by ``(contract_version, route, source_hash)``.

The compiler is intentionally framework-only: it accepts plain ``route ->
source`` mappings and never reads the filesystem.
"""

from __future__ import annotations

import hashlib
from collections import OrderedDict
from typing import Any, Dict, Iterable, List, Optional, Tuple

from mcl_sdk.model import BaseModel, Field

from ...domain.contract.diagnostics import DiagnosticItem, DiagnosticSeverity
from ...domain.contract.pages import (
    ENTRY_ROUTE,
    PageIndexEntry,
    SpacePageIndex,
    derive_page_index,
    hash_source,
    normalize_route,
    page_title,
    split_route,
)
from ...domain.contract.schema import LanguageType
from ...domain.parser.ir_generator import IRProjector
from .mcl_compiler import apply_chart_artifacts, mark_user_styled_nodes
from .orchestrator import CompileOrchestrator

DEFAULT_ARTIFACT_CACHE_SIZE = 64


class PageArtifact(BaseModel):
    """Everything the browser needs to mount one page."""

    route: str
    source_path: str
    source_hash: str
    page_namespace: str
    ir: Dict[str, Any] = Field(default_factory=dict)
    style_text: str = ""
    initial_state: Dict[str, Any] = Field(default_factory=dict)
    poll_manifests: List[Dict[str, Any]] = Field(default_factory=list)
    diagnostics: List[Dict[str, Any]] = Field(default_factory=list)
    script_methods: List[str] = Field(default_factory=list)
    title: str = ""
    size_bytes: int = 0

    def cache_key(self, contract_version: str, runtime_mode: str = "legacy") -> Tuple[str, str, str, str]:
        return (contract_version, str(runtime_mode or "legacy"), self.route, self.source_hash)


class PageArtifactSet(BaseModel):
    entry: str = ENTRY_ROUTE
    index: SpacePageIndex = Field(default_factory=SpacePageIndex)
    artifact: Optional[PageArtifact] = None
    diagnostics: List[Dict[str, Any]] = Field(default_factory=list)

    def summaries(self) -> List[Dict[str, Any]]:
        return self.index.summaries()


class PageArtifactCache:
    """Bounded LRU keyed by ``(contract_version, runtime_mode, route, source_hash)``."""

    def __init__(self, max_entries: int = DEFAULT_ARTIFACT_CACHE_SIZE) -> None:
        self._entries: "OrderedDict[Tuple[str, str, str, str], PageArtifact]" = OrderedDict()
        self._max_entries = max(1, int(max_entries))
        self.hits = 0
        self.misses = 0

    def get(self, key: Tuple[str, str, str, str]) -> Optional[PageArtifact]:
        artifact = self._entries.get(key)
        if artifact is None:
            self.misses += 1
            return None
        self._entries.move_to_end(key)
        self.hits += 1
        return artifact

    def put(self, artifact: PageArtifact, contract_version: str, runtime_mode: str = "legacy") -> PageArtifact:
        key = artifact.cache_key(contract_version, runtime_mode)
        self._entries[key] = artifact
        self._entries.move_to_end(key)
        while len(self._entries) > self._max_entries:
            self._entries.popitem(last=False)
        return artifact

    def clear(self) -> None:
        self._entries.clear()

    def stats(self) -> Dict[str, int]:
        return {"hits": self.hits, "misses": self.misses, "entries": len(self._entries)}


def _dump_diagnostics(diagnostics: Iterable[Any]) -> List[Dict[str, Any]]:
    dumped: List[Dict[str, Any]] = []
    for item in diagnostics or []:
        if hasattr(item, "model_dump"):
            dumped.append(item.model_dump())
        elif isinstance(item, dict):
            dumped.append(item)
    return dumped


def page_namespace_for(route: str, contract_version: str, source_hash: str) -> str:
    """CSS namespace unique to one page and one source revision.

    Per-page namespaces stop a page's compiled styles from leaking into a
    sibling page that is mounted later.
    """
    normalized = normalize_route(route)
    token = hashlib.sha1(
        f"{contract_version}\0{normalized}\0{source_hash}".encode("utf-8")
    ).hexdigest()[:8]
    slug = normalized.strip("/").replace("/", "-") or "main"
    return f"mcl-page-{slug}-{token}"


class PageArtifactCompiler:
    """Compile one page source into a :class:`PageArtifact`."""

    def __init__(
        self,
        orchestrator: Optional[CompileOrchestrator] = None,
        cache: Optional[PageArtifactCache] = None,
    ) -> None:
        self.orchestrator = orchestrator or CompileOrchestrator()
        self.cache = cache or PageArtifactCache()
        # The compile snapshot is kept for the page's script methods (the
        # runtime must register them to invoke page-local methods). It shares
        # the artifact cache budget.
        self._snapshots: "OrderedDict[Tuple[str, str, str, str], Any]" = OrderedDict()

    def snapshot_for(self, artifact: PageArtifact, contract_version: str, runtime_mode: str = "legacy") -> Any:
        return self._snapshots.get(artifact.cache_key(contract_version, runtime_mode))

    def _remember_snapshot(self, key: Tuple[str, str, str], snapshot: Any) -> None:
        self._snapshots[key] = snapshot
        self._snapshots.move_to_end(key)
        while len(self._snapshots) > self.cache._max_entries:  # noqa: SLF001 - same budget by design
            self._snapshots.popitem(last=False)

    def compile_page(
        self,
        *,
        route: str,
        source: str,
        contract_version: str,
        profile_name: str = "strict",
        source_path: Optional[str] = None,
        runtime_mode: str = "legacy",
    ) -> PageArtifact:
        normalized_route, _ = split_route(route)
        source_hash = hash_source(source)
        # ``runtime_mode`` changes the projected method table (structured vs
        # legacy), so the same source compiled for two modes is not the same
        # artifact.
        cache_key = (contract_version, str(runtime_mode or "legacy"), normalized_route, source_hash)
        cached = self.cache.get(cache_key)
        if cached is not None:
            return cached

        # Routes are one to one with files, so the source path is derivable.
        from ...domain.contract.pages import source_path_for_route

        resolved_source_path = source_path or source_path_for_route(normalized_route)
        namespace = page_namespace_for(normalized_route, contract_version, source_hash)
        from .orchestrator import CompileRequest

        snapshot = self.orchestrator.compile(
            CompileRequest(
                source_code=source,
                language_type=LanguageType.MCL,
                contract_version=contract_version,
                profile_name=profile_name,
                target="browser",
                page_namespace=namespace,
                runtime_mode=runtime_mode,
            )
        )
        diagnostics = _dump_diagnostics(snapshot.diagnostics)
        ir_node = snapshot.ir_node
        render = snapshot.render_artifacts
        if ir_node is None or render is None:
            artifact = PageArtifact(
                route=normalized_route,
                source_path=resolved_source_path,
                source_hash=source_hash,
                page_namespace=namespace,
                diagnostics=diagnostics
                or [
                    {
                        "severity": DiagnosticSeverity.ERROR.value,
                        "code": "PAGE_COMPILE_FAILED",
                        "message": "页面编译失败",
                        "path": resolved_source_path,
                    }
                ],
                title=page_title(source),
                size_bytes=len(source.encode("utf-8")),
            )
            self.cache.put(artifact, contract_version, runtime_mode)
            self._remember_snapshot(cache_key, snapshot)
            return artifact

        # The browser IR must carry chart styles and the "user styled" marker so
        # SDK default styles do not override page styles.
        apply_chart_artifacts(
            ir_node,
            {item["node_id"]: item for item in render.chart_components},
        )
        mark_user_styled_nodes(ir_node, set(render.style.styled_node_ids))
        poll_manifests = _project_poll_manifests(snapshot)
        script_methods = _project_script_method_names(snapshot)
        artifact = PageArtifact(
            route=normalized_route,
            source_path=resolved_source_path,
            source_hash=source_hash,
            page_namespace=namespace,
            ir=ir_node.model_dump(by_alias=True, exclude_none=True),
            style_text=render.style.css_text,
            initial_state=dict(render.runtime.page_initial_state or {}),
            poll_manifests=[manifest.model_dump() for manifest in poll_manifests],
            diagnostics=diagnostics,
            script_methods=script_methods,
            title=page_title(source),
            size_bytes=len(source.encode("utf-8")),
        )
        self.cache.put(artifact, contract_version, runtime_mode)
        self._remember_snapshot(cache_key, snapshot)
        return artifact


def _project_poll_manifests(snapshot: Any) -> List[Any]:
    ast_node = getattr(snapshot, "ast_node", None)
    if not ast_node:
        return []
    try:
        return IRProjector(LanguageType.MCL).project_poll_manifests(ast_node)
    except ValueError:
        return []


def _project_script_method_names(snapshot: Any) -> List[str]:
    ast_node = getattr(snapshot, "ast_node", None)
    if not ast_node:
        return []
    for child in getattr(ast_node, "children", []):
        if getattr(child, "node_type", None) == "script":
            try:
                from ...domain.parser.script_parser import ScriptBlockParser

                parsed = ScriptBlockParser().parse(child.properties.get("code", ""))
                return sorted(parsed.methods.keys())
            except Exception:  # pragma: no cover - defensive
                return []
    return []


def build_page_index(
    page_sources: Dict[str, str],
    *,
    extra_paths: Optional[Iterable[str]] = None,
) -> SpacePageIndex:
    """Derive the index for a ``relative path -> source`` page mapping."""
    paths = set(page_sources.keys()) | set(extra_paths or ())
    return derive_page_index(paths, route_sources=page_sources)


def page_entry_for(index: SpacePageIndex, route: str) -> Optional[PageIndexEntry]:
    return index.pages.get(normalize_route(route))
