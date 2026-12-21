"""Turn ``pageOptions`` into one bounded, addressable inspection result.

This is the single place that decides which read mode wins, how a cursor is
issued and how the character budget is applied.  Hosts only resolve the route,
read the file and attach the result to ``result.mcl.page``.
"""

from __future__ import annotations

import json
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from mcl_sdk.application.compiler.mcl_compiler import compile_selector

from .diffing import SnapshotSourceStore, diff_sources
from .inventory import build_inventory, iter_view_nodes, parse_page_ast
from .source_document import (
    DEFAULT_MAX_CHARS,
    InspectionError,
    PageInspectionContext,
    SECTION_NAMES,
    SourceDocument,
    build_outline,
    paginate_line_entries,
    query_fingerprint,
    render_entries,
    resolve_context,
    resolve_max_chars,
    resolve_max_hits,
    search_document,
)
from .style_analysis import (
    INSPECT_NAMESPACE,
    StyleRule,
    analyze_style,
    class_names,
    collect_style_rules,
)

DEFAULT_HINT = (
    "The full source is not included. Read it in slices: pageOptions.ranges (line ranges), "
    "pageOptions.sections (view/style/script), pageOptions.search, pageOptions.analysis (style), "
    "pageOptions.inventory or pageOptions.outline. Pass includeSource: true only when the whole "
    "file is really needed."
)
ACCESS_HINT = "Source-derived options require mode: DEVELOPMENT. ACCESS only exposes the route and the page index."

_PAGE_OPTION_ALIASES: Dict[str, str] = {
    "withLineNumbers": "withLineNumbers",
    "with_line_numbers": "withLineNumbers",
    "maxChars": "maxChars",
    "max_chars": "maxChars",
    "maxHits": "maxHits",
    "max_hits": "maxHits",
    "includeSource": "includeSource",
    "include_source": "includeSource",
    "fromSnapshot": "fromSnapshot",
    "from_snapshot": "fromSnapshot",
    "toSnapshot": "toSnapshot",
    "to_snapshot": "toSnapshot",
    "sectionManifest": "sectionManifest",
}

_VALID_PAGE_OPTIONS = frozenset({
    "ranges",
    "sections",
    "maxChars",
    "sectionManifest",
    "diff",
    "inventory",
    "page",
    "includeSource",
    "cursor",
    "maxHits",
    "analysis",
    "withLineNumbers",
    "toSnapshot",
    "fromSnapshot",
    "outline",
    "search",
})

_DIFF_ALIASES: Dict[str, str] = {
    "fromSnapshot": "fromSnapshot",
    "from_snapshot": "fromSnapshot",
    "toSnapshot": "toSnapshot",
    "to_snapshot": "toSnapshot",
}

_SEARCH_ALIASES: Dict[str, str] = {
    "query": "query",
    "regex": "regex",
    "scope": "scope",
    "maxHits": "maxHits",
    "max_hits": "maxHits",
    "context": "context",
    "selectors": "selectors",
    "cursor": "cursor",
}


def normalize_page_options(raw: Any) -> Dict[str, Any]:
    """Normalize camelCase / snake_case ``pageOptions`` aliases."""

    if raw is None or raw == {}:
        return {}
    if not isinstance(raw, dict):
        raise InspectionError(
            "PAGE_OPTIONS_INVALID",
            "pageOptions must be an object.",
            hint='Pass pageOptions as an object, e.g. {"ranges": [[1, 40]]}.',
        )
    options: Dict[str, Any] = {}
    unknown: List[str] = []
    for key, value in raw.items():
        canonical = _PAGE_OPTION_ALIASES.get(str(key), str(key))
        if canonical not in _VALID_PAGE_OPTIONS:
            unknown.append(str(key))
            continue
        options[canonical] = value
    if unknown:
        raise InspectionError(
            "PAGE_OPTIONS_INVALID",
            f"Unknown pageOptions key(s): {', '.join(sorted(unknown))}.",
            hint="Use ranges, sections, search, analysis, inventory, outline, diff or includeSource.",
        )
    search = options.get("search")
    if isinstance(search, dict):
        normalized_search: Dict[str, Any] = {}
        for key, value in search.items():
            normalized_search[_SEARCH_ALIASES.get(str(key), str(key))] = value
        # A cursor always paginates the whole response, so the search-level
        # alias is lifted to the top level; two different cursors are a caller
        # bug rather than something to silently pick between.
        search_cursor = normalized_search.pop("cursor", None)
        top_cursor = options.get("cursor")
        if search_cursor:
            if top_cursor and str(top_cursor) != str(search_cursor):
                raise InspectionError(
                    "SEARCH_CURSOR_CONFLICT",
                    "pageOptions.cursor 与 search.cursor 不一致。",
                    hint="只保留一个 cursor。",
                )
            options["cursor"] = search_cursor
        options["search"] = normalized_search
    diff = options.get("diff")
    if isinstance(diff, dict):
        normalized_diff: Dict[str, Any] = {}
        for key, value in diff.items():
            normalized_diff[_DIFF_ALIASES.get(str(key), str(key))] = value
        options["diff"] = normalized_diff
    return options


def has_source_detail(options: Dict[str, Any]) -> bool:
    """True when the caller asked to read source content, not just the index."""

    for key in ("ranges", "sections", "search", "analysis", "inventory", "outline", "diff", "includeSource"):
        if key in options and options.get(key) not in (None, False, [], {}):
            return True
    return False


def _resolve_operation(options: Dict[str, Any]) -> str:
    """Pick the winning read mode; a cursor never changes the mode."""

    if options.get("diff"):
        return "diff"
    if options.get("ranges"):
        return "ranges"
    if options.get("sections"):
        return "sections"
    if options.get("search"):
        return "search"
    if options.get("analysis"):
        return "analysis"
    if options.get("inventory"):
        return "inventory"
    if options.get("outline"):
        return "outline"
    if options.get("includeSource"):
        return "source"
    return "outline"


def _normalize_ranges(raw: Any) -> List[List[int]]:
    if raw is None:
        return []
    if not isinstance(raw, (list, tuple)):
        raise InspectionError("RANGE_INVALID", "ranges 必须是 [[start, end], ...] 形式")
    normalized: List[List[int]] = []
    for item in raw:
        if not isinstance(item, (list, tuple)) or len(item) != 2:
            raise InspectionError("RANGE_INVALID", f"行区间格式无效: {item!r}")
        try:
            start = int(item[0])
            end = int(item[1])
        except (TypeError, ValueError):
            raise InspectionError("RANGE_INVALID", f"行区间必须是整数: {item!r}")
        if start < 1 or end < start:
            raise InspectionError("RANGE_INVALID", f"行区间必须满足 1 <= start <= end: {item!r}")
        normalized.append([start, end])
    return normalized


def _normalize_sections(raw: Any) -> List[str]:
    if raw is None:
        return []
    if isinstance(raw, str):
        candidates = [raw]
    elif isinstance(raw, (list, tuple)):
        candidates = [str(item) for item in raw]
    else:
        raise InspectionError("SECTION_UNKNOWN", f"sections 格式无效: {raw!r}")
    names: List[str] = []
    unknown: List[str] = []
    for item in candidates:
        name = item.strip().lower()
        if name not in SECTION_NAMES:
            unknown.append(item)
            continue
        if name not in names:
            names.append(name)
    if unknown:
        raise InspectionError(
            "SECTION_UNKNOWN",
            f"未知的分区: {', '.join(unknown)}",
            hint=f"可用分区: {', '.join(SECTION_NAMES)}",
        )
    return names


def _paginate_items(
    items: Sequence[Any],
    offset: int,
    max_chars: int,
    max_items: Optional[int] = None,
) -> Tuple[List[Any], Optional[int]]:
    """Keep as many serialized items as fit the budget."""

    selected: List[Any] = []
    total_chars = 0
    consumed = 0
    for item in items[offset:]:
        cost = len(json.dumps(item, ensure_ascii=False, default=str)) + 1
        if selected and total_chars + cost > max_chars:
            break
        selected.append(item)
        total_chars += cost
        consumed += 1
        if max_items is not None and consumed >= max_items:
            break
    next_offset = offset + consumed if offset + consumed < len(items) else None
    return selected, next_offset


def _cursor_out(
    context: PageInspectionContext,
    op: str,
    query_hash: str,
    next_offset: Optional[int],
) -> Optional[str]:
    if next_offset is None:
        return None
    from .source_document import encode_cursor

    return encode_cursor(context.cursor_payload(op, next_offset, query_hash))


def build_page_payload(
    document: SourceDocument,
    options: Optional[Dict[str, Any]] = None,
    context: Optional[PageInspectionContext] = None,
    snapshot_store: Optional[SnapshotSourceStore] = None,
    current_source: str = "",
) -> Dict[str, Any]:
    """One bounded inspection result for one page source."""

    opts = normalize_page_options(options or {})
    ctx = context or PageInspectionContext(etag=document.etag)
    if not ctx.etag:
        ctx.etag = document.etag
    max_chars = resolve_max_chars(opts.get("maxChars", DEFAULT_MAX_CHARS))
    with_line_numbers = bool(opts.get("withLineNumbers"))
    operation = _resolve_operation(opts)
    query_hash = _operation_query_hash(operation, opts)
    offset = ctx.resume_offset(opts.get("cursor"), operation, query_hash)

    payload: Dict[str, Any] = {
        "status": "ok",
        "route": ctx.route,
        "path": ctx.path,
        "etag": ctx.etag,
        "totalLines": document.total_lines,
        "op": operation,
        "sectionManifest": document.manifest(),
    }

    if operation == "ranges":
        payload.update(_read_ranges(document, opts, ctx, max_chars, with_line_numbers))
    elif operation == "sections":
        payload.update(_read_sections(document, opts, ctx, max_chars))
    elif operation == "search":
        payload.update(_read_search(document, opts, ctx, max_chars))
    elif operation == "analysis":
        payload.update(_read_analysis(document, opts, ctx))
    elif operation == "inventory":
        payload.update(_read_inventory(document, opts, ctx))
    elif operation == "outline":
        payload.update(_read_outline(document, opts, ctx, max_chars))
    elif operation == "diff":
        payload.update(_read_diff(document, opts, snapshot_store, current_source))
    else:
        payload.update(_read_source(document, opts, ctx, max_chars, with_line_numbers))

    payload["nextCursor"] = payload.get("nextCursor") or _cursor_out(
        ctx, operation, query_hash, payload.get("nextOffset")
    )
    payload["hasMore"] = bool(payload.get("nextCursor"))
    return payload


def _operation_query_hash(operation: str, opts: Dict[str, Any]) -> str:
    """Fingerprint of the options that define one paginated read."""

    if operation == "ranges":
        return query_fingerprint({"op": "ranges", "ranges": opts.get("ranges")})
    if operation == "search":
        return query_fingerprint({"op": "search", "search": opts.get("search")})
    if operation == "sections":
        return query_fingerprint({"op": "sections", "sections": opts.get("sections")})
    return query_fingerprint({"op": operation})


def _read_ranges(
    document: SourceDocument,
    opts: Dict[str, Any],
    context: PageInspectionContext,
    max_chars: int,
    with_line_numbers: bool,
) -> Dict[str, Any]:
    ranges = _normalize_ranges(opts.get("ranges"))
    if not ranges:
        raise InspectionError("RANGE_INVALID", "ranges 不能为空")
    entries: List[Tuple[int, str]] = []
    seen: set[int] = set()
    clamped = False
    for start, end in ranges:
        if start > document.total_lines:
            raise InspectionError(
                "RANGE_OUT_OF_BOUNDS",
                f"起始行 {start} 超出文档总行数 {document.total_lines}",
            )
        effective_end = end
        if end > document.total_lines:
            effective_end = document.total_lines
            clamped = True
        for number, text in document.line_entries(start, effective_end):
            if number in seen:
                continue
            seen.add(number)
            entries.append((number, text))
    offset = context.resume_offset(
        opts.get("cursor"),
        "ranges",
        query_fingerprint({"op": "ranges", "ranges": opts.get("ranges")}),
    )
    paged = paginate_line_entries(entries, offset, max_chars, with_line_numbers)
    return {
        "content": paged["content"],
        "returnedLines": paged["returnedLines"],
        "returnedChars": paged["returnedChars"],
        "truncated": paged["truncated"],
        "clamped": clamped,
        "nextOffset": paged.get("nextOffset"),
    }


def _read_sections(
    document: SourceDocument,
    opts: Dict[str, Any],
    context: PageInspectionContext,
    max_chars: int,
) -> Dict[str, Any]:
    names = _normalize_sections(opts.get("sections"))
    if not names:
        raise InspectionError("SECTION_UNKNOWN", "sections 不能为空")
    sections: List[Dict[str, Any]] = []
    remaining = max_chars
    for name in names:
        span = document.section(name)
        if span is None or span.line_count <= 0:
            sections.append({"name": name, "found": False})
            continue
        entries = document.section_entries(name)
        content = render_entries(entries, bool(opts.get("withLineNumbers")))
        truncated = False
        if len(content) > remaining:
            content = content[: max(0, remaining)]
            truncated = True
        remaining = max(0, remaining - len(content))
        item: Dict[str, Any] = {
            "name": name,
            "found": True,
            "content": content,
            "openLine": span.open_line,
            "closeLine": span.close_line,
            "startLine": span.start_line,
            "endLine": span.end_line,
            "lineCount": span.line_count,
        }
        if truncated:
            item["truncated"] = True
        sections.append(item)
    return {
        "sections": sections,
        "truncated": any(item.get("truncated") for item in sections),
    }


def _read_search(
    document: SourceDocument,
    opts: Dict[str, Any],
    context: PageInspectionContext,
    max_chars: int,
) -> Dict[str, Any]:
    search = dict(opts.get("search") or {})
    query = search.get("query")
    selectors = search.get("selectors")
    max_hits = resolve_max_hits(search.get("maxHits", opts.get("maxHits")))
    result = search_document(
        document,
        query if isinstance(query, str) else "",
        regex=bool(search.get("regex")),
        scope=search.get("scope"),
        max_hits=max_hits,
        context=resolve_context(search.get("context")),
        offset=context.resume_offset(
            opts.get("cursor"), "search", _operation_query_hash("search", opts)
        ),
        max_chars=max_chars,
        cursor_factory=lambda next_offset: _cursor_out(
            context, "search", _operation_query_hash("search", opts), next_offset
        ),
        selectors=[str(item) for item in selectors] if selectors else None,
    )
    return {"search": result}


def _read_analysis(
    document: SourceDocument,
    opts: Dict[str, Any],
    context: PageInspectionContext,
) -> Dict[str, Any]:
    rules, rejected = collect_style_rules(document)
    report = analyze_style(document, rules, rejected)
    return {"analysis": "style", "style": report}


def _read_inventory(
    document: SourceDocument,
    opts: Dict[str, Any],
    context: PageInspectionContext,
) -> Dict[str, Any]:
    rules, _rejected = collect_style_rules(document)
    return {"inventory": build_inventory(document, rules)}


def _read_outline(
    document: SourceDocument,
    opts: Dict[str, Any],
    context: PageInspectionContext,
    max_chars: int,
) -> Dict[str, Any]:
    outline = build_outline(document)
    nodes = outline.get("view") or []
    kept, next_offset = _paginate_items(nodes, 0, max_chars)
    outline["view"] = kept
    outline["viewReturned"] = len(kept)
    # The default mode is a map, not the source: say so explicitly and point at
    # the slice options, so a caller does not mistake it for a failed read.
    return {
        "outline": outline,
        "sections": outline.get("sections") or [],
        "source_omitted": True,
        "hint": DEFAULT_HINT,
        "nextOffset": next_offset,
    }


def _read_source(
    document: SourceDocument,
    opts: Dict[str, Any],
    context: PageInspectionContext,
    max_chars: int,
    with_line_numbers: bool,
) -> Dict[str, Any]:
    entries = document.line_entries(1, document.total_lines)
    paged = paginate_line_entries(entries, 0, max_chars, with_line_numbers)
    # `content` is the field a range read uses, so a whole-source read exposes
    # the same key; `source_code` stays as the documented entry-point alias.
    return {
        "content": paged["content"],
        "source_code": paged["content"],
        "returnedLines": paged["returnedLines"],
        "returnedChars": paged["returnedChars"],
        "truncated": paged["truncated"],
        "nextOffset": paged.get("nextOffset"),
    }


def _snapshot_space_id(snapshot: Any) -> str:
    if isinstance(snapshot, dict):
        return str(snapshot.get("spaceId") or snapshot.get("space_id") or "")
    return ""


def _read_diff(
    document: SourceDocument,
    opts: Dict[str, Any],
    snapshot_store: Optional[SnapshotSourceStore],
    current_source: str,
) -> Dict[str, Any]:
    """Section-aware diff between two recorded snapshots, or one and the working copy."""

    if snapshot_store is None:
        raise InspectionError(
            "SNAPSHOT_SOURCE_UNAVAILABLE",
            "当前宿主没有可用快照源码存储，无法比较快照。",
        )
    diff_opts = dict(opts.get("diff") or {})
    from_snapshot = diff_opts.get("fromSnapshot")
    to_snapshot = diff_opts.get("toSnapshot")
    if not from_snapshot:
        raise InspectionError("PAGE_OPTIONS_INVALID", "diff 需要 fromSnapshot。")
    if not to_snapshot:
        raise InspectionError("PAGE_OPTIONS_INVALID", "diff 需要 toSnapshot，或使用 current。")

    def resolve(snapshot: Any) -> Optional[Dict[str, str]]:
        space_id = _snapshot_space_id(snapshot) or str(
            (opts.get("spaceId") if isinstance(opts, dict) else "") or ""
        )
        name = str(snapshot if not isinstance(snapshot, dict) else snapshot.get("snapshotId") or "")
        if not space_id:
            # A bare snapshot id: look it up in whichever Space retains it.
            for candidate in _known_spaces(snapshot_store):
                found = snapshot_store.files(candidate, name)
                if found is not None:
                    return found
            return None
        return snapshot_store.files(space_id, name)

    from_files = resolve(from_snapshot)
    if from_files is None:
        raise InspectionError(
            "SNAPSHOT_SOURCE_UNAVAILABLE",
            "该快照没有记录页面源码（进程重启后 LRU 会丢失）。",
        )
    if str(to_snapshot).lower() == "current":
        to_files: Dict[str, str] = {"main.mcl": current_source or document.text}
    else:
        resolved = resolve(to_snapshot)
        if resolved is None:
            raise InspectionError(
                "SNAPSHOT_SOURCE_UNAVAILABLE",
                "目标快照没有记录页面源码。",
            )
        to_files = resolved

    path = next(iter(to_files.keys()), "main.mcl")
    if path not in from_files:
        path = next(iter(from_files.keys()), path)
    return {
        "diff": diff_sources(
            from_files.get(path, ""),
            to_files.get(path, ""),
            path=path,
        )
    }


def _known_spaces(snapshot_store: SnapshotSourceStore) -> List[str]:
    spaces = getattr(snapshot_store, "_records", {}) or {}
    return list(spaces.keys())
