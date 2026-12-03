"""Read-only data inspection helpers for the standalone reference host.

The MCL tools need two very different things from ``data``:

* a schema (roots, collections, field types) without leaking business values;
* an explicit, bounded query that returns records.

These helpers keep that split in one place so both the HTTP host and tests use
the same rules.  They never write to the store and never return a value unless
the caller supplied an explicit query target.
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional, Tuple

MAX_QUERY_LIMIT = 500
DEFAULT_QUERY_LIMIT = 50


def value_type(value: Any) -> str:
    """Return a JSON-oriented type name without exposing the value itself."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, dict):
        return "object"
    if isinstance(value, list):
        return "array"
    return "unknown"


def _visible_keys(value: Dict[str, Any], mode: str) -> List[str]:
    keys = list(value.keys())
    if mode == "ACCESS":
        keys = [key for key in keys if not str(key).startswith("_")]
    return sorted(keys, key=str)


def node_descriptor(value: Any, mode: str, deep: bool = True) -> Dict[str, Any]:
    """Describe one node while guaranteeing that no node value is serialized."""
    result: Dict[str, Any] = {"type": value_type(value)}
    if isinstance(value, dict):
        result["field_count"] = len(_visible_keys(value, mode))
    elif isinstance(value, list):
        result["length"] = len(value)
        if value:
            result["item_types"] = sorted({value_type(item) for item in value})
            object_items = [item for item in value if isinstance(item, dict)]
            if deep and object_items:
                field_names = sorted({str(key) for item in object_items for key in _visible_keys(item, mode)})
                result["item_fields"] = {
                    key: node_descriptor(
                        next((item[key] for item in object_items if key in item), None),
                        mode,
                        deep=False,
                    )
                    for key in field_names
                }
    return result


def summarize_node(value: Any, mode: str, deep: bool = True) -> Dict[str, Any]:
    """Return only the current node's direct schema, never its values."""
    summary = node_descriptor(value, mode, deep=deep)
    if isinstance(value, dict):
        summary["fields"] = {
            str(key): node_descriptor(value[key], mode, deep=deep)
            for key in _visible_keys(value, mode)
        }
    return summary


def resolve_path(value: Any, path: str) -> Tuple[bool, Any]:
    """Resolve a dot path through objects and numeric list indexes."""
    current = value
    for segment in str(path).split("."):
        if not segment:
            return False, None
        if isinstance(current, dict) and segment in current:
            current = current[segment]
        elif isinstance(current, list) and segment.isdigit():
            index = int(segment)
            if index >= len(current):
                return False, None
            current = current[index]
        else:
            return False, None
    return True, current


def _strip_private(value: Any, mode: str) -> Any:
    if mode != "ACCESS":
        return value
    if isinstance(value, dict):
        return {
            key: _strip_private(item, mode)
            for key, item in value.items()
            if not str(key).startswith("_")
        }
    if isinstance(value, list):
        return [_strip_private(item, mode) for item in value]
    return value


def roots_schema(data: Dict[str, Any], mode: str, deep: bool = False) -> Dict[str, Any]:
    return {
        str(root): summarize_node(value, mode, deep=deep)
        for root, value in sorted((data or {}).items(), key=lambda item: str(item[0]))
    }


def collections_schema(store: Any, mode: str) -> Dict[str, Any]:
    """Describe each collection from a tiny sample; values never leave this function."""
    if store is None:
        return {}
    result: Dict[str, Any] = {}
    for name in store.collections():
        sample = store.query({"collection": name, "limit": 5, "order": [("id", "asc")]})
        fields: Dict[str, Any] = {}
        for row in sample.rows:
            for key, value in dict(row).items():
                if mode == "ACCESS" and str(key).startswith("_"):
                    continue
                if key not in fields or fields[key].get("type") == "null":
                    fields[str(key)] = node_descriptor(value, mode)
        result[str(name)] = {
            "source": "db",
            "count": store.count(name, {}),
            "fields": fields,
        }
    return result


def _bounded_limit(raw: Any) -> int:
    try:
        value = int(raw)
    except (TypeError, ValueError):
        value = DEFAULT_QUERY_LIMIT
    return max(1, min(MAX_QUERY_LIMIT, value))


def _project_rows(rows: Iterable[Any], fields: Optional[List[str]]) -> List[Any]:
    selected = [str(field) for field in (fields or []) if str(field)]
    if not selected:
        return list(rows)
    projected: List[Any] = []
    for row in rows:
        if isinstance(row, dict):
            projected.append({key: row.get(key) for key in selected})
        else:
            projected.append(row)
    return projected


def query_collection(store: Any, options: Dict[str, Any], mode: str) -> Dict[str, Any]:
    """Run one bounded ``db`` query. Returns values only for an explicit query."""
    collection = str(options.get("collection") or "").strip()
    if not collection:
        return {
            "status": "error",
            "code": "DATA_COLLECTION_REQUIRED",
            "message": "dataOptions.query.collection is required for a db query.",
        }
    if store is None:
        return {
            "collection": collection,
            "rows": [],
            "next_cursor": None,
            "total": 0,
            "note": "No db collection is materialized yet; load the Space or run a method that uses db.",
        }
    record_id = str(options.get("recordId") or options.get("record_id") or "").strip()
    if record_id:
        record = store.get(collection, record_id)
        return {"collection": collection, "record": _strip_private(record, mode)}
    query = {
        "collection": collection,
        "where": options.get("where") or {},
        "fields": options.get("fields") or [],
        "order": options.get("order") or [("updated_at", "desc")],
        "limit": _bounded_limit(options.get("limit")),
    }
    cursor = options.get("cursor")
    if cursor not in (None, ""):
        query["cursor"] = str(cursor)
    page = store.query(query)
    rows = [_strip_private(dict(row), mode) for row in page.rows]
    return {
        "collection": collection,
        "rows": rows,
        "next_cursor": page.next_cursor,
        "total": page.total,
    }


def query_root(data: Dict[str, Any], options: Dict[str, Any], mode: str) -> Dict[str, Any]:
    """Read one ``self.data`` root (optionally a dot path) on explicit request."""
    root = str(options.get("root") or "").strip()
    if not root:
        return {
            "status": "error",
            "code": "DATA_ROOT_REQUIRED",
            "message": "dataOptions.query.root is required for a self.data query.",
        }
    current_data = data or {}
    if root not in current_data:
        return {
            "status": "error",
            "code": "DATA_ROOT_NOT_FOUND",
            "message": f"Data root not found: {root}",
            "available": sorted(str(key) for key in current_data.keys()),
        }
    value = current_data[root]
    path = str(options.get("path") or "").strip()
    if path:
        found, value = resolve_path(value, path)
        if not found:
            return {
                "status": "error",
                "code": "INVALID_DATA_PATH",
                "message": f"Invalid data path: {root}.{path}",
            }
    limit = _bounded_limit(options.get("limit"))
    fields = options.get("fields") or []
    if isinstance(value, list):
        rows = [_strip_private(row, mode) for row in value[:limit]]
        return {
            "root": root,
            "path": path or None,
            "rows": _project_rows(rows, fields),
            "total": len(value),
        }
    projected = _strip_private(value, mode)
    if isinstance(projected, dict) and fields:
        projected = {str(field): projected.get(str(field)) for field in fields if str(field)}
    return {"root": root, "path": path or None, "value": projected}


def inspect_data(data: Dict[str, Any], store: Any, mode: str, options: Dict[str, Any]) -> Dict[str, Any]:
    """Return schema by default; return values only when ``options.query`` is set."""
    path = str((options or {}).get("path") or "").strip()
    if path:
        found, node = resolve_path(data, path)
        if not found:
            first, _, rest = path.partition(".")
            if store is not None and first in store.collections():
                page = store.query({"collection": first, "limit": 1, "order": [("id", "asc")]})
                row = dict(page.rows[0]) if page.rows else {}
                found, node = resolve_path(row, rest) if rest else (True, row)
        if not found:
            return {
                "values": None,
                "status": "error",
                "code": "INVALID_DATA_PATH",
                "message": f"Invalid data path: {path}",
            }
        return {
            "node": {"path": path, "schema": summarize_node(node, mode)},
            "values": None,
            "note": "Schema for one node; pass dataOptions.query to read records.",
        }
    query = options.get("query") if isinstance(options, dict) else None
    if not isinstance(query, dict) or not query:
        return {
            "schema": {
                "roots": roots_schema(data, mode),
                "collections": collections_schema(store, mode),
            },
            "values": None,
            "note": (
                "Schema only. Pass dataOptions.query with collection or root "
                "(and fields to project) to read actual records."
            ),
        }
    if query.get("collection"):
        values = query_collection(store, query, mode)
    elif query.get("root"):
        values = query_root(data, query, mode)
    else:
        return {
            "values": None,
            "status": "error",
            "code": "DATA_QUERY_TARGET_REQUIRED",
            "message": "dataOptions.query needs collection (db) or root (self.data).",
        }
    return {
        "values": values,
        "note": "Values are returned only for the explicit query above.",
    }
