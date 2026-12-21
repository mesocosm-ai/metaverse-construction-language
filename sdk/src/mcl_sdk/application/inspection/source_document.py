"""Addressable, budgeted reads over one MCL page source.

Everything here is a pure function over text: no filesystem, no workspace and
no runtime state.  Hosts (the local MCL tool and the reference host) resolve a
route/path and hand the source in, so both expose exactly the same inspection
semantics.

The module owns:

* section detection (``<view>`` / ``<style>`` / ``<script>``),
* line-range and section reads,
* literal/regex search with context,
* the script outline (methods, state, comments),
* the ``maxChars`` budget and the stateless ``cursor`` pagination token.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
from dataclasses import dataclass, field

from mcl_sdk.application.compiler.mcl_compiler import compile_selector
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

SECTION_NAMES: Tuple[str, ...] = ("view", "style", "script")

DEFAULT_MAX_CHARS = 8000
HARD_MAX_CHARS = 12000
DEFAULT_MAX_HITS = 50
HARD_MAX_HITS = 200
HARD_MAX_CONTEXT = 5
CURSOR_VERSION = 1

SECTION_OPEN = re.compile(r"<(view|style|script)>")


class InspectionError(Exception):
    """A page-option failure that maps onto a stable tool error code."""

    def __init__(self, code: str, message: str = "", hint: str = "") -> None:
        super().__init__(message or code)
        self.code = code
        self.message = message or code
        self.hint = hint

    def to_payload(self) -> Dict[str, Any]:
        return {"code": self.code, "message": self.message, "hint": self.hint}


@dataclass(frozen=True)
class SectionSpan:
    """One top-level ``<view>`` / ``<style>`` / ``<script>`` block."""

    name: str
    open_line: int
    close_line: int

    @property
    def start_line(self) -> int:
        return self.open_line + 1

    @property
    def end_line(self) -> int:
        return self.close_line - 1

    @property
    def line_count(self) -> int:
        return max(0, self.close_line - self.open_line - 1)

    def manifest(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "openLine": self.open_line,
            "closeLine": self.close_line,
            "startLine": self.start_line,
            "endLine": self.end_line,
            "lineCount": self.line_count,
        }


@dataclass
class SearchHit:
    """One search result line plus its surrounding context lines."""

    line: int
    text: str
    section: str = ""
    context: List[Dict[str, Any]] = field(default_factory=list)
    selector: str = ""
    compiled_selector: str = ""
    kind: str = ""

    def to_payload(self) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "line": self.line,
            "text": self.text,
            "section": self.section,
        }
        if self.context:
            payload["context"] = self.context
        if self.selector:
            payload["selector"] = self.selector
        if self.compiled_selector:
            payload["compiledSelector"] = self.compiled_selector
        if self.kind:
            payload["kind"] = self.kind
        return payload


@dataclass
class SourceDocument:
    """A page source split into addressable lines and sections."""

    _lines: List[str]
    _sections: List[SectionSpan]
    text: str

    def __init__(self, source: str) -> None:
        self.text = source or ""
        self._lines = self.text.split("\n")
        self._sections = self._scan_sections()

    @property
    def lines(self) -> List[str]:
        return self._lines

    @property
    def total_lines(self) -> int:
        return len(self._lines)

    @property
    def etag(self) -> str:
        digest = hashlib.sha1(self.text.encode("utf-8")).hexdigest()
        return f"sha1-{digest[:16]}"

    def line(self, number: int) -> str:
        if 1 <= number <= self.total_lines:
            return self._lines[number - 1]
        return ""

    def line_entries(self, start: int, end: int) -> List[Tuple[int, str]]:
        start = max(1, int(start))
        end = min(self.total_lines, int(end))
        if end < start:
            return []
        return [(number, self._lines[number - 1]) for number in range(start, end + 1)]

    @property
    def sections(self) -> List[SectionSpan]:
        if self._sections is None:
            self._sections = self._scan_sections()
        return list(self._sections)

    def _scan_sections(self) -> List[SectionSpan]:
        spans: List[SectionSpan] = []
        open_name: Optional[str] = None
        open_line = 0
        for index, raw in enumerate(self._lines, start=1):
            stripped = raw.strip()
            if open_name is None:
                matched = SECTION_OPEN.fullmatch(stripped)
                if matched:
                    open_name = matched.group(1)
                    open_line = index
                continue
            if stripped != f"</{open_name}>":
                continue
            spans.append(SectionSpan(open_name, open_line, index))
            open_name = None
        return spans

    def section(self, name: str) -> Optional[SectionSpan]:
        for span in self.sections:
            if span.name == name:
                return span
        return None

    def manifest(self) -> List[Dict[str, Any]]:
        return [span.manifest() for span in self.sections]

    def section_of_line(self, line: int) -> str:
        for span in self.sections:
            if span.open_line < line < span.close_line:
                return span.name
        return ""

    def section_entries(self, name: str) -> List[Tuple[int, str]]:
        span = self.section(name)
        if span is None or span.line_count <= 0:
            return []
        return self.line_entries(span.start_line, span.end_line)


def resolve_max_chars(raw: Any) -> int:
    if raw is None or raw == "":
        return DEFAULT_MAX_CHARS
    try:
        value = int(raw)
    except (TypeError, ValueError):
        raise InspectionError("PAGE_BUDGET_INVALID", f"maxChars 必须是正整数: {raw!r}")
    if value <= 0:
        raise InspectionError("PAGE_BUDGET_INVALID", f"maxChars 必须大于 0: {value}")
    return min(value, HARD_MAX_CHARS)


def resolve_max_hits(raw: Any) -> int:
    if raw is None or raw == "":
        return DEFAULT_MAX_HITS
    try:
        value = int(raw)
    except (TypeError, ValueError):
        raise InspectionError("SEARCH_QUERY_INVALID", f"maxHits 必须是正整数: {raw!r}")
    if value <= 0:
        raise InspectionError("SEARCH_QUERY_INVALID", f"maxHits 必须大于 0: {value}")
    return min(value, HARD_MAX_HITS)


def resolve_context(raw: Any) -> int:
    if raw is None or raw == "":
        return 0
    try:
        value = int(raw)
    except (TypeError, ValueError):
        raise InspectionError("SEARCH_QUERY_INVALID", f"context 必须是整数: {raw!r}")
    return max(0, min(value, HARD_MAX_CONTEXT))


def query_fingerprint(payload: Any) -> str:
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def encode_cursor(payload: Dict[str, Any]) -> str:
    body = dict(payload or {})
    body["v"] = CURSOR_VERSION
    raw = json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return base64.urlsafe_b64encode(raw.encode("utf-8")).decode("ascii").rstrip("=")


def decode_cursor(cursor: str) -> Dict[str, Any]:
    if not cursor:
        return {}
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        raw = base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8")
        payload = json.loads(raw)
    except Exception as exc:  # noqa: BLE001 - any malformed token is one error
        raise InspectionError("CURSOR_INVALID", f"游标无法解析: {exc}") from exc
    if not isinstance(payload, dict):
        raise InspectionError("CURSOR_INVALID", "游标内容不是对象")
    if payload.get("v") != CURSOR_VERSION:
        raise InspectionError("CURSOR_INVALID", "游标版本已过期")
    return payload


@dataclass
class PageInspectionContext:
    """Identity attached to every cursor so pagination cannot cross pages."""

    space_id: str = ""
    route: str = ""
    path: str = ""
    etag: str = ""

    def cursor_payload(self, op: str, offset: int, query_hash: str) -> Dict[str, Any]:
        return {
            "spaceId": self.space_id,
            "route": self.route,
            "path": self.path,
            "etag": self.etag,
            "op": op,
            "q": query_hash,
            "offset": int(offset),
        }

    def resume_offset(self, cursor: Any, op: str, query_hash: str) -> int:
        if not cursor:
            return 0
        payload = decode_cursor(str(cursor))
        if (
            payload.get("spaceId") != self.space_id
            or payload.get("route") != self.route
            or payload.get("path") != self.path
            or payload.get("etag") != self.etag
            or payload.get("op") != op
            or payload.get("q") != query_hash
        ):
            raise InspectionError("CURSOR_STALE", "游标与当前页面或选项不再匹配")
        try:
            return max(0, int(payload.get("offset") or 0))
        except (TypeError, ValueError):
            raise InspectionError("CURSOR_INVALID", "游标 offset 无效")


def format_line_entry(line: int, text: str, with_line_numbers: bool) -> str:
    if with_line_numbers:
        return f"{line:>6} | {text}"
    return text


def paginate_line_entries(
    entries: Sequence[Tuple[int, str]],
    offset: int,
    max_chars: int,
    with_line_numbers: bool = False,
) -> Dict[str, Any]:
    """Render as many measurable lines as ``max_chars`` allows."""

    rendered: List[str] = []
    returned_lines = 0
    total_chars = 0
    consumed = 0
    for line, text in entries[offset:]:
        formatted = format_line_entry(line, text, with_line_numbers)
        cost = len(formatted) + 1
        if rendered and total_chars + cost > max_chars:
            break
        rendered.append(formatted)
        returned_lines += 1
        total_chars += cost
        consumed += 1
    content = "\n".join(rendered)
    truncated = (offset + consumed) < len(entries)
    return {
        "content": content,
        "returnedLines": returned_lines,
        "returnedChars": len(content),
        "truncated": truncated,
        "nextOffset": offset + consumed if truncated else None,
    }


def render_entries(entries: Sequence[Tuple[int, str]], with_line_numbers: bool = False) -> str:
    return "\n".join(format_line_entry(line, text, with_line_numbers) for line, text in entries)


def paginate_hits(
    hits: Sequence[SearchHit],
    offset: int,
    max_chars: int,
    max_items: Optional[int] = None,
) -> Dict[str, Any]:
    """Serialize as many hits as fit the character and item budgets."""

    payload: List[Dict[str, Any]] = []
    total_chars = 0
    consumed = 0
    for hit in hits[offset:]:
        item = hit.to_payload()
        cost = len(json.dumps(item, ensure_ascii=False)) + 1
        if payload and total_chars + cost > max_chars:
            break
        if max_items is not None and consumed >= max_items:
            break
        payload.append(item)
        total_chars += cost
        consumed += 1
    truncated = (offset + consumed) < len(hits)
    return {
        "hits": payload,
        "truncated": truncated,
        "nextOffset": offset + consumed if truncated else None,
    }


def _line_matches(text: str, query: str, regex: bool) -> bool:
    if regex:
        return re.search(query, text) is not None
    return query in text


def search_document(
    document: SourceDocument,
    query: str,
    *,
    regex: bool = False,
    scope: Optional[Sequence[str]] = None,
    max_hits: int = DEFAULT_MAX_HITS,
    context: int = 0,
    offset: int = 0,
    max_chars: int = DEFAULT_MAX_CHARS,
    selectors: Optional[Sequence[str]] = None,
    cursor_factory: Optional[Any] = None,
) -> Dict[str, Any]:
    """Literal/regex (or compiled-selector) search over one document."""

    if selectors:
        return _search_selectors(document, selectors, max_hits, max_chars)
    if not query:
        raise InspectionError("SEARCH_QUERY_INVALID", "搜索关键词不能为空")
    scope_names = _normalize_scope(scope)
    pattern = None
    if regex:
        try:
            pattern = re.compile(query)
        except re.error as exc:
            raise InspectionError("SEARCH_REGEX_INVALID", f"正则表达式无效: {exc}") from exc

    hits: List[SearchHit] = []
    truncated = False
    for number, text in enumerate(document.lines, start=1):
        section = document.section_of_line(number)
        if scope_names and section not in scope_names:
            continue
        matched = pattern.search(text) is not None if pattern else (query in text)
        if not matched:
            continue
        hits.append(
            SearchHit(
                line=number,
                text=text,
                section=section,
                context=_context_lines(document, number, context, section),
                kind="text",
            )
        )
    payload = paginate_hits(hits, offset, max_chars, max_items=max_hits)
    payload["totalHits"] = len(hits)
    if len(hits) > max_hits and payload.get("nextOffset") is None:
        payload["nextOffset"] = offset + max_hits
        payload["truncated"] = True
    next_offset = payload.get("nextOffset")
    if cursor_factory is not None:
        payload["nextCursor"] = cursor_factory(next_offset)
    else:
        payload["nextCursor"] = (
            encode_cursor(
                {
                    "spaceId": "",
                    "route": "",
                    "path": "",
                    "etag": document.etag,
                    "op": "search",
                    "q": query_fingerprint({"op": "search", "search": {}}),
                    "offset": next_offset,
                }
            )
            if next_offset is not None
            else None
        )
    payload["hasMore"] = payload["nextCursor"] is not None
    return payload


def _search_selectors(
    document: SourceDocument,
    selectors: Sequence[str],
    max_hits: int,
    max_chars: int,
) -> Dict[str, Any]:
    """Match compiled selectors against style rules and view nodes."""

    from .inventory import iter_view_nodes, parse_page_ast
    from .style_analysis import analyze_style, class_names

    wanted: List[str] = []
    for selector in selectors or []:
        text = str(selector or "").strip()
        if not text:
            continue
        wanted.append(text)
    if not wanted:
        raise InspectionError("SEARCH_SELECTOR_INVALID", "选择器不能为空")
    for item in wanted:
        if compile_selector(item, "mcl-page-inspect") is None:
            raise InspectionError(
                "SEARCH_SELECTOR_INVALID",
                f"选择器语法无效: {item}",
            )

    hits: List[SearchHit] = []
    analysis = analyze_style(document)
    for rule in analysis.get("rules", []):
        selector_text = str(rule.get("selector") or "")
        compiled = str(rule.get("compiledSelector") or "")
        matched = False
        for item in wanted:
            probe = compile_selector(item, "mcl-page-inspect")
            if probe is None:
                continue
            if selector_text == item or (probe.compiled and probe.compiled == compiled):
                matched = True
                break
        if matched:
            hits.append(
                SearchHit(
                    line=int(rule.get("line") or 0),
                    text=selector_text,
                    section="style",
                    selector=selector_text,
                    compiled_selector=compiled,
                    kind="style",
                )
            )

    try:
        tree = parse_page_ast(document.text)
    except Exception:  # noqa: BLE001 - a malformed view only loses node hits
        tree = None
    if tree is not None:
        for node in iter_view_nodes(tree):
            node_id = str(node.get("id") or "")
            classes = [str(item) for item in (node.get("classes") or [])]
            matched_item = ""
            for item in wanted:
                probe = compile_selector(item, "mcl-page-inspect")
                if probe is None:
                    continue
                if probe.priority == "ID" and node_id == probe.value:
                    matched_item = item
                    break
                if probe.priority == "CLASS" and probe.value in classes:
                    matched_item = item
                    break
                if probe.priority == "COMPONENT" and probe.value == node.get("component"):
                    matched_item = item
                    break
            if not matched_item:
                continue
            line = int(node.get("line") or 0)
            hits.append(
                SearchHit(
                    line=line,
                    text=document.line(line),
                    section="view",
                    selector=matched_item,
                    kind="view",
                )
            )

    hits.sort(key=lambda hit: (hit.section != "view", hit.line))
    payload = paginate_hits(hits, 0, max_chars, max_items=max_hits)
    payload["totalHits"] = len(hits)
    payload["selectors"] = wanted
    payload["nextCursor"] = None
    payload["hasMore"] = False
    return payload


def _normalize_scope(scope: Optional[Sequence[str]]) -> List[str]:
    if not scope:
        return []
    if isinstance(scope, str):
        candidates = [scope]
    else:
        candidates = [str(item) for item in scope]
    names: List[str] = []
    for item in candidates:
        name = item.strip().lower()
        if name in SECTION_NAMES and name not in names:
            names.append(name)
    if candidates and not names:
        raise InspectionError("SECTION_UNKNOWN", f"未知的分区: {', '.join(candidates)}")
    return names


def _context_lines(
    document: SourceDocument,
    line: int,
    context: int,
    section: str,
) -> List[Dict[str, Any]]:
    if context <= 0:
        return []
    start = max(1, line - context)
    end = min(document.total_lines, line + context)
    entries: List[Dict[str, Any]] = []
    for number in range(start, end + 1):
        if number == line:
            continue
        if section and document.section_of_line(number) != section:
            continue
        entries.append({"line": number, "text": document.line(number)})
    return entries


STATE_HEADER = re.compile(r"^state\s*:\s*$")
METHOD_HEADER = re.compile(r"^def\s+([A-Za-z_][A-Za-z0-9_]*)\s*:\s*$")
DECORATOR = re.compile(r"^@([A-Za-z_][A-Za-z0-9_]*)\s*:\s*(.*)$")
STATE_FIELD = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\s*(?:\(\s*([A-Za-z_][A-Za-z0-9_]*)\s*\))?\s*:\s*(.+)$")
COMMENT_TITLE = re.compile(r"^#\s*(?!#)(.*)$")


def script_outline(document: SourceDocument) -> Dict[str, Any]:
    """Methods, state fields and comment titles of one ``<script>`` block."""

    span = document.section("script")
    if span is None or span.line_count <= 0:
        return {"methods": [], "state": [], "comments": [], "title": "", "startLine": 0, "endLine": 0}

    methods: List[Dict[str, Any]] = []
    state_fields: List[Dict[str, Any]] = []
    comments: List[Dict[str, Any]] = []
    title = ""
    in_state = False
    current: Optional[Dict[str, Any]] = None

    for number in range(span.start_line, span.end_line + 1):
        raw = document.line(number)
        stripped = raw.strip()
        if not stripped:
            continue
        if stripped.startswith("#"):
            matched = COMMENT_TITLE.match(stripped)
            if matched:
                text = matched.group(1).strip()
                comments.append({"line": number, "text": stripped})
                if text and not title:
                    title = text
            continue
        if STATE_HEADER.match(stripped):
            in_state = True
            current = None
            continue
        method_match = METHOD_HEADER.match(stripped)
        if method_match:
            in_state = False
            current = {
                "name": method_match.group(1),
                "line": number,
                "desc": "",
                "decorators": [],
            }
            methods.append(current)
            continue
        decorator_match = DECORATOR.match(stripped)
        if decorator_match and current is not None:
            name = decorator_match.group(1)
            value = decorator_match.group(2).strip()
            if name == "desc":
                current["desc"] = _unquote(value)
            else:
                current["decorators"].append({"name": name, "value": value})
            continue
        if in_state:
            field_match = STATE_FIELD.match(stripped)
            if field_match:
                state_fields.append(
                    {
                        "name": field_match.group(1),
                        "type": field_match.group(2) or "",
                        "default": _strip_default(field_match.group(3)),
                        "line": number,
                    }
                )
    # `@desc` names the behaviour being delivered, so the first one is the page
    # description; a method without its own annotation keeps it.
    page_desc = next((item["desc"] for item in methods if item["desc"]), "")
    for item in methods:
        if not item["desc"]:
            item["desc"] = page_desc
    return {
        "methods": methods,
        "state": state_fields,
        "comments": comments,
        "title": title,
        "desc": page_desc,
        "startLine": span.start_line,
        "endLine": span.end_line,
    }


def _unquote(value: str) -> str:
    text = (value or "").strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in ("'", '"'):
        return text[1:-1]
    return text


def _strip_default(value: str) -> str:
    text = (value or "").strip()
    # Inline comments after a default value are documentation, not the value.
    if "#" in text:
        head, _, tail = text.partition("#")
        if "//" not in head:
            text = head.strip() or text
    return text


def build_outline(document: SourceDocument) -> Dict[str, Any]:
    """Structural outline of one page: sections, view nodes and script."""

    from .inventory import outline_view_nodes, parse_page_ast

    sections = document.manifest()
    view_nodes: List[Dict[str, Any]] = []
    view_total = 0
    try:
        tree = parse_page_ast(document.text)
    except Exception:  # noqa: BLE001 - a malformed view yields an empty outline
        tree = None
    if tree is not None:
        view_nodes, view_total = outline_view_nodes(tree)
    return {
        "sections": sections,
        "view": view_nodes,
        "viewTotal": view_total,
        "script": script_outline(document),
        "totalLines": document.total_lines,
        "etag": document.etag,
    }
