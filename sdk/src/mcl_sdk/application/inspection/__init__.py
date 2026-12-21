"""Page inspection for ``mcl_inspect_space``.

This layer is I/O free: it reads one page source string and returns a bounded,
addressable report.  It lives next to the tool that owns it (``local``) rather
than inside the vendored SDK mirror, so a ``sync_mcl_sdk`` run cannot delete it.
"""

from __future__ import annotations

from .diffing import (
    DEFAULT_SNAPSHOTS_PER_SPACE,
    MAX_CHANGE_LINES,
    SnapshotSourceRecord,
    SnapshotSourceStore,
    diff_sources,
    split_source_sections,
)
from .inventory import (
    build_inventory,
    iter_view_nodes,
    outline_view_nodes,
    parse_page_ast,
)
from .mcs_inspection import (
    filter_mcs_source,
    mcs_method_filter_error,
    normalize_mcs_options,
    select_mcs_method_names,
    split_mcs_methods,
)
from .page_inspection import (
    ACCESS_HINT,
    DEFAULT_HINT,
    build_page_payload,
    has_source_detail,
    normalize_page_options,
)
from .source_document import (
    DEFAULT_MAX_CHARS,
    DEFAULT_MAX_HITS,
    HARD_MAX_CHARS,
    HARD_MAX_HITS,
    InspectionError,
    PageInspectionContext,
    SearchHit,
    SectionSpan,
    SourceDocument,
    build_outline,
    decode_cursor,
    encode_cursor,
    format_line_entry,
    paginate_hits,
    paginate_line_entries,
    query_fingerprint,
    render_entries,
    script_outline,
    search_document,
)
from .style_analysis import (
    INSPECT_NAMESPACE,
    StyleRule,
    analyze_style,
    class_names,
    collect_style_rules,
)

__all__ = [
    "ACCESS_HINT",
    "DEFAULT_HINT",
    "DEFAULT_MAX_CHARS",
    "DEFAULT_MAX_HITS",
    "DEFAULT_SNAPSHOTS_PER_SPACE",
    "HARD_MAX_CHARS",
    "HARD_MAX_HITS",
    "INSPECT_NAMESPACE",
    "InspectionError",
    "MAX_CHANGE_LINES",
    "PageInspectionContext",
    "SearchHit",
    "SectionSpan",
    "SnapshotSourceRecord",
    "SnapshotSourceStore",
    "SourceDocument",
    "StyleRule",
    "analyze_style",
    "build_inventory",
    "build_outline",
    "build_page_payload",
    "class_names",
    "collect_style_rules",
    "decode_cursor",
    "diff_sources",
    "encode_cursor",
    "filter_mcs_source",
    "format_line_entry",
    "has_source_detail",
    "iter_view_nodes",
    "mcs_method_filter_error",
    "normalize_mcs_options",
    "normalize_page_options",
    "outline_view_nodes",
    "paginate_hits",
    "paginate_line_entries",
    "parse_page_ast",
    "query_fingerprint",
    "render_entries",
    "script_outline",
    "search_document",
    "select_mcs_method_names",
    "split_mcs_methods",
    "split_source_sections",
]
