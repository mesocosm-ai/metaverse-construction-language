"""Page routing contract for multi-page Spaces.

A Space has exactly one entry page, ``main.mcl``, mapped to ``/``.  Every other
``.mcl`` file is a page whose route is its own path with the extension removed:

    main.mcl                  -> /
    sub_pages/kb.mcl          -> /sub_pages/kb
    sub_pages/kb/detail.mcl   -> /sub_pages/kb/detail

There is deliberately no routes file, no page manifest file, and no directory
default page.  The filesystem is the only source of truth; the route table is a
compile-time derivative that lives in memory only.

This module is pure: it never touches the filesystem, so any host (local app,
reference server, test) can derive the same index from a list of relative paths.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional, Tuple
from urllib.parse import parse_qsl, urlencode

from mcl_sdk.model import BaseModel, Field

PAGE_EXTENSION = ".mcl"
ENTRY_SOURCE_PATH = "main.mcl"
ENTRY_ROUTE = "/"
MAX_ROUTE_DEPTH = 8
MAX_ROUTE_LENGTH = 256

# Framework directories.  A ``.mcl`` file inside one of them is a resource, not
# a page; the compiler reports it as a diagnostic instead of routing it.
RESERVED_DIRECTORIES: Tuple[str, ...] = (
    "assets",
    "data",
    "skills",
    "tests",
    "runtime",
    "references",
    "scripts",
    "node_modules",
)

_ROUTE_SEGMENT = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]*$")
_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")


class PageRouteError(ValueError):
    """A route failure with a stable machine-readable code."""

    def __init__(self, code: str, message: str, *, route: str = "") -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.route = route


class PageIndexEntry(BaseModel):
    """One derived page: a route and the file that defines it."""

    route: str
    source_path: str
    size_bytes: int = 0
    title: str = ""
    is_entry: bool = False
    source_hash: str = ""

    def as_summary(self) -> Dict[str, Any]:
        return {
            "route": self.route,
            "source_path": self.source_path,
            "size_bytes": self.size_bytes,
            "title": self.title,
            "is_entry": self.is_entry,
        }


class SpacePageIndex(BaseModel):
    entry: str = ENTRY_ROUTE
    pages: Dict[str, PageIndexEntry] = Field(default_factory=dict)
    diagnostics: List[Dict[str, Any]] = Field(default_factory=list)

    def routes(self) -> List[str]:
        return sorted(self.pages.keys(), key=_route_sort_key)

    def uses(self, route: str) -> bool:
        return normalize_route(route) in self.pages

    def entry_page(self) -> Optional[PageIndexEntry]:
        return self.pages.get(self.entry) or self.pages.get(ENTRY_ROUTE)

    def summaries(self) -> List[Dict[str, Any]]:
        return [self.pages[route].as_summary() for route in self.routes()]


def _route_sort_key(route: str) -> Tuple[int, str]:
    # Entry first, then shortest path, then alphabetical for a stable listing.
    return (0 if route == ENTRY_ROUTE else 1, route.casefold())


def is_page_source_path(relative_path: str) -> bool:
    return str(relative_path or "").strip().casefold().endswith(PAGE_EXTENSION)


def reserved_directory_for(relative_path: str) -> Optional[str]:
    """Return the reserved directory that owns ``relative_path``, if any."""
    parts = [part for part in str(relative_path or "").replace("\\", "/").split("/") if part]
    for part in parts[:-1]:
        lowered = part.casefold()
        if lowered in RESERVED_DIRECTORIES or lowered.startswith("."):
            return part
    return None


def route_for_source_path(relative_path: str) -> str:
    """Derive the route of one page source file.

    Raises :class:`PageRouteError` for paths that cannot be a page so callers
    never silently route an unsafe path.
    """
    raw = str(relative_path or "").strip().replace("\\", "/").lstrip("/")
    if not raw:
        raise PageRouteError("ROUTE_INVALID", "A page source path is required")
    if not raw.casefold().endswith(PAGE_EXTENSION):
        raise PageRouteError("ROUTE_INVALID", f"Not a page source: {raw}", route=raw)
    stem = raw[: -len(PAGE_EXTENSION)]
    if stem == "main":
        return ENTRY_ROUTE
    if stem.casefold() == "main":
        raise PageRouteError("ROUTE_INVALID", "main.mcl must be lower case", route=raw)
    route = "/" + stem
    return validate_route(route)


def source_path_for_route(route: str) -> str:
    normalized = normalize_route(route)
    if normalized == ENTRY_ROUTE:
        return ENTRY_SOURCE_PATH
    return normalized.lstrip("/") + PAGE_EXTENSION


def validate_route(route: str) -> str:
    """Validate and normalize one route path (no query string)."""
    value = str(route or "").strip().replace("\\", "/")
    if not value:
        raise PageRouteError("ROUTE_INVALID", "A route is required")
    if not value.startswith("/"):
        raise PageRouteError("ROUTE_INVALID", f"Routes must start with '/': {value}", route=value)
    if value == "/":
        return ENTRY_ROUTE
    if value.endswith("/"):
        raise PageRouteError("ROUTE_INVALID", f"Routes must not end with '/': {value}", route=value)
    if len(value) > MAX_ROUTE_LENGTH:
        raise PageRouteError("ROUTE_TOO_LONG", f"Route exceeds {MAX_ROUTE_LENGTH} characters", route=value)
    segments = value.split("/")[1:]
    if any(segment in {"", ".", ".."} for segment in segments):
        raise PageRouteError("ROUTE_INVALID", f"Route contains an empty or relative segment: {value}", route=value)
    if len(segments) > MAX_ROUTE_DEPTH:
        raise PageRouteError("ROUTE_TOO_DEEP", f"Route exceeds {MAX_ROUTE_DEPTH} levels", route=value)
    for segment in segments:
        if not _ROUTE_SEGMENT.match(segment):
            raise PageRouteError("ROUTE_INVALID", f"Unsafe route segment: {segment}", route=value)
        if segment.casefold() == "main":
            raise PageRouteError("ROUTE_RESERVED", "The route segment 'main' is reserved", route=value)
    return value


def normalize_route(route: str) -> str:
    return validate_route(route)


def split_route(route_with_query: str) -> Tuple[str, Dict[str, str]]:
    """Split ``/a/b?x=1&y=2`` into a validated route and a string query map."""
    raw = str(route_with_query or "").strip()
    path, _, query_string = raw.partition("?")
    normalized = normalize_route(path or ENTRY_ROUTE)
    query: Dict[str, str] = {}
    if query_string:
        for key, value in parse_qsl(query_string, keep_blank_values=True):
            if key not in query:
                query[key] = value
    return normalized, query


def join_route_query(route: str, query: Optional[Dict[str, Any]] = None) -> str:
    normalized = normalize_route(route)
    clean: Dict[str, str] = {}
    for key, value in (query or {}).items():
        if value is None:
            continue
        text = str(key or "").strip()
        if not text:
            continue
        clean[text] = str(value)
    if not clean:
        return normalized
    return normalized + "?" + urlencode(sorted(clean.items()))


def is_external_href(href: str) -> bool:
    """True for links the host must not turn into a page navigation."""
    value = str(href or "").strip()
    if not value:
        return True
    if value.startswith("//"):
        return True
    if value.startswith("#"):
        return True
    return bool(_SCHEME.match(value))


def is_internal_href(href: str) -> bool:
    value = str(href or "").strip()
    return value.startswith("/") and not is_external_href(value)


def resolve_navigation_target(current_route: str, target: str) -> str:
    """Resolve ``navigate``/``href`` targets against the current route path.

    Relative targets follow URL semantics: they resolve against the *directory*
    of the current route, not against the current page file:

        current=/sub_pages/kb  "./detail"  -> /sub_pages/detail
        current=/sub_pages/kb  "../list"   -> /list
        current=/sub_pages/kb/detail "./edit" -> /sub_pages/kb/edit
    """
    raw = str(target or "").strip()
    if not raw:
        raise PageRouteError("ROUTE_INVALID", "A navigation target is required")
    if is_external_href(raw):
        raise PageRouteError("ROUTE_EXTERNAL", f"External target is not a page route: {raw}", route=raw)
    path, _, query_string = raw.partition("?")
    suffix = f"?{query_string}" if query_string else ""
    current = normalize_route(current_route or ENTRY_ROUTE)
    if path.startswith("/"):
        return normalize_route(path) + suffix
    base_parts = [part for part in current.split("/")[1:] if part]
    # A route's directory is the route minus its last segment.
    base_parts = base_parts[:-1] if base_parts else []
    for part in path.replace("\\", "/").split("/"):
        if part in {"", "."}:
            continue
        if part == "..":
            if not base_parts:
                raise PageRouteError("ROUTE_INVALID", f"Target escapes the Space root: {raw}", route=raw)
            base_parts.pop()
            continue
        base_parts.append(part)
    route = "/" + "/".join(base_parts) if base_parts else ENTRY_ROUTE
    return normalize_route(route) + suffix


def derive_page_index(
    source_paths: Iterable[str],
    *,
    route_sources: Optional[Dict[str, str]] = None,
) -> SpacePageIndex:
    """Derive the page index from a Space's relative file paths.

    ``route_sources`` optionally supplies the source text per relative path so
    the index can report a title and a content hash without re-reading files.
    """
    index = SpacePageIndex()
    seen: Dict[str, str] = {}
    texts = route_sources or {}
    for relative in sorted({str(path or "").strip() for path in source_paths if path}):
        if not is_page_source_path(relative):
            continue
        reserved = reserved_directory_for(relative)
        if reserved:
            index.diagnostics.append(
                {
                    "severity": "information",
                    "code": "PAGE_IN_RESERVED_DIR",
                    "message": f"{relative} 位于保留目录 {reserved}/，未参与路由",
                    "path": relative,
                }
            )
            continue
        try:
            route = route_for_source_path(relative)
        except PageRouteError as exc:
            index.diagnostics.append(
                {
                    "severity": "error",
                    "code": exc.code,
                    "message": exc.message,
                    "path": relative,
                }
            )
            continue
        if route in seen:
            index.diagnostics.append(
                {
                    "severity": "error",
                    "code": "ROUTE_CONFLICT",
                    "message": f"{relative} 与 {seen[route]} 路由冲突（大小写不敏感）: {route}",
                    "path": relative,
                    "route": route,
                }
            )
            continue
        claimed = {value.casefold() for value in seen}
        if route.casefold() in claimed:
            index.diagnostics.append(
                {
                    "severity": "error",
                    "code": "ROUTE_CONFLICT",
                    "message": f"{relative} 与已存在页面路由大小写冲突: {route}",
                    "path": relative,
                    "route": route,
                }
            )
            continue
        seen[route] = relative
        text = texts.get(relative)
        index.pages[route] = PageIndexEntry(
            route=route,
            source_path=relative,
            size_bytes=len(text.encode("utf-8")) if text is not None else 0,
            title=_first_title(text or ""),
            is_entry=route == ENTRY_ROUTE,
            source_hash=hash_source(text) if text is not None else "",
        )
    return index


_NAVIGATE_LITERAL = re.compile(r"self\.(?:navigate|replace)\(\s*(['\"])(?P<target>[^'\"]+)\1")
_HREF_LITERAL = re.compile(r'"(?:href|Href)"\s*:\s*"([^"]+)"')


def literal_navigation_targets(source: str) -> List[str]:
    """Literal ``self.navigate``/``self.replace`` targets and internal hrefs.

    Only literals are collected: a target built from variables cannot be checked
    without running the page, so it is deliberately skipped.
    """
    targets: List[str] = []
    for match in _NAVIGATE_LITERAL.finditer(source or ""):
        targets.append(match.group("target").strip())
    for match in _HREF_LITERAL.finditer(source or ""):
        value = match.group(1).strip()
        if is_internal_href(value):
            targets.append(value)
    return targets


def navigation_link_diagnostics(
    source: str,
    *,
    current_route: str,
    routes: Iterable[str],
) -> List[Dict[str, Any]]:
    """Report literal page links that do not resolve to a page file.

    A stale internal link does not stop a page from rendering, so this is a
    warning: the host still shows its page-not-found state at runtime.
    """
    known = {normalize_route(route) for route in routes}
    seen: set = set()
    diagnostics: List[Dict[str, Any]] = []
    for target in literal_navigation_targets(source):
        if target in seen:
            continue
        seen.add(target)
        try:
            resolved = resolve_navigation_target(current_route, target)
        except PageRouteError as exc:
            diagnostics.append(
                {
                    "severity": "warning",
                    "code": exc.code,
                    "message": f"页面链接无法解析: {target}",
                    "target": target,
                }
            )
            continue
        route = resolved.split("?", 1)[0]
        if route in known:
            continue
        diagnostics.append(
            {
                "severity": "warning",
                "code": "PAGE_LINK_TARGET_NOT_FOUND",
                "message": f"页面链接目标不存在: {target} -> {route}",
                "target": target,
                "route": route,
            }
        )
    return diagnostics


def page_title(source: str) -> str:
    return _first_title(source or "")


def hash_source(source: Optional[str]) -> str:
    import hashlib

    return hashlib.sha256((source or "").encode("utf-8")).hexdigest()


def _first_title(source: str) -> str:
    """Best-effort page title from the source: first heading or first text."""
    for raw_line in source.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("#"):
            return line.lstrip("#").strip()[:120]
        if line.startswith("<") or line.startswith("["):
            # MCL syntax: [text: "..."] / [1: "..."] style headings.
            match = re.search(r'\[\s*(?:text|标题)\s*:\s*"([^"]{1,120})"', line)
            if match:
                return match.group(1)
            continue
    return ""
