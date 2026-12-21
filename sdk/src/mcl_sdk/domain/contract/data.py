"""Collection query contract shared by MCS methods and storage adapters.

The contract is deliberately small: a query is a filter, an optional field
projection, an allow-listed sort and a bounded page.  It never exposes raw SQL,
offsets, or a full-collection scan to page code.

Adapters implement :class:`~mcl_sdk.application.runtime.datastore.DataStorePort`;
this module only defines the wire shapes and the pure filtering/sorting helpers
so every adapter behaves the same way.
"""

from __future__ import annotations

import base64
import json
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple
from urllib.parse import quote

from mcl_sdk.model import BaseModel, Field

DEFAULT_QUERY_LIMIT = 50
MAX_QUERY_LIMIT = 500
MAX_BATCH_OPERATIONS = 100
MAX_COLLECTION_NAME = 64

FILTER_OPS = ("eq", "ne", "gt", "gte", "lt", "lte", "in", "nin", "like", "exists")
SORT_DIRECTIONS = ("asc", "desc")

_OP_ALIASES = {
    "$eq": "eq",
    "$ne": "ne",
    "$gt": "gt",
    "$gte": "gte",
    "$lt": "lt",
    "$lte": "lte",
    "$in": "in",
    "$nin": "nin",
    "$like": "like",
    "$exists": "exists",
}


class DataStoreError(ValueError):
    """A structured data-store failure with a stable error code."""

    def __init__(self, code: str, message: str, **details: Any) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details

    def as_dict(self) -> Dict[str, Any]:
        return {"code": self.code, "message": self.message, **self.details}


class RecordConflict(DataStoreError):
    """Optimistic-concurrency failure: the record changed under the writer."""

    def __init__(self, collection: str, record_id: str, expected: Optional[int], actual: Optional[int], latest: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(
            "CONFLICT",
            f"Record {collection}/{record_id} changed (expected version {expected}, actual {actual})",
            collection=collection,
            record_id=record_id,
            expected_version=expected,
            actual_version=actual,
            latest=latest,
        )


class DataStoreUnavailable(DataStoreError):
    def __init__(self, message: str = "No data store is configured for this Space") -> None:
        super().__init__("DATA_STORE_UNAVAILABLE", message)


class CollectionNotFound(DataStoreError):
    def __init__(self, collection: str) -> None:
        super().__init__("COLLECTION_NOT_FOUND", f"Collection not found: {collection}", collection=collection)


class RecordNotFound(DataStoreError):
    def __init__(self, collection: str, record_id: str) -> None:
        super().__init__("RECORD_NOT_FOUND", f"Record not found: {collection}/{record_id}", collection=collection, record_id=record_id)


class DataQueryError(DataStoreError):
    pass


class DataQuery(BaseModel):
    collection: str
    where: Dict[str, Any] = Field(default_factory=dict)
    fields: Optional[List[str]] = None
    order: List[Tuple[str, str]] = Field(default_factory=list)
    limit: int = DEFAULT_QUERY_LIMIT
    cursor: Optional[str] = None

    def normalized(self) -> "DataQuery":
        return normalize_query(self)


class DataPage(BaseModel):
    collection: str
    rows: List[Dict[str, Any]] = Field(default_factory=list)
    next_cursor: Optional[str] = None
    total: Optional[int] = None

    def as_dict(self) -> Dict[str, Any]:
        return {
            "collection": self.collection,
            "rows": self.rows,
            "next_cursor": self.next_cursor,
            "total": self.total,
        }


class DataRecordChange(BaseModel):
    """One applied write, used for change logs and incremental client updates."""

    collection: str
    op: str
    record_id: str
    version: int = 0
    patch: Optional[Dict[str, Any]] = None


def validate_collection_name(raw: Any) -> str:
    value = str(raw or "").strip()
    if not value:
        raise DataQueryError("COLLECTION_REQUIRED", "A collection name is required")
    if len(value) > MAX_COLLECTION_NAME:
        raise DataQueryError("COLLECTION_INVALID", f"Collection name exceeds {MAX_COLLECTION_NAME} characters")
    if not all(character.isalnum() or character in "_-." for character in value):
        raise DataQueryError("COLLECTION_INVALID", f"Unsafe collection name: {value}")
    if value.startswith((".", "-", "_")):
        raise DataQueryError("COLLECTION_INVALID", f"Collection name must start with a letter or digit: {value}")
    return value


def _normalize_order(raw: Any) -> List[Tuple[str, str]]:
    if not raw:
        return []
    if not isinstance(raw, (list, tuple)):
        raise DataQueryError("ORDER_INVALID", "order must be a list of (field, direction)")
    order: List[Tuple[str, str]] = []
    for item in raw:
        if isinstance(item, str):
            field_name, direction = item, "asc"
        elif isinstance(item, (list, tuple)) and len(item) == 2:
            field_name, direction = str(item[0]), str(item[1])
        elif isinstance(item, dict):
            field_name = str(item.get("field") or "")
            direction = str(item.get("direction") or "asc")
        else:
            raise DataQueryError("ORDER_INVALID", "order entries must be a field name or (field, direction)")
        field_name = field_name.strip()
        direction = direction.strip().lower()
        if not field_name:
            raise DataQueryError("ORDER_INVALID", "order field is required")
        if direction not in SORT_DIRECTIONS:
            raise DataQueryError("ORDER_INVALID", f"Unsupported sort direction: {direction}")
        order.append((field_name, direction))
    return order[:3]


def normalize_where(where: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Validate a filter map and normalize ``$op``/``{"$op": value}`` forms."""
    if where is None:
        return {}
    if not isinstance(where, dict):
        raise DataQueryError("WHERE_INVALID", "where must be an object")
    normalized: Dict[str, Any] = {}
    for raw_key, raw_value in where.items():
        key = str(raw_key or "").strip()
        if not key:
            raise DataQueryError("WHERE_INVALID", "where keys must be non-empty")
        # A dot path is allowed, but never a leading dot, a `$` segment or an
        # empty segment: those would either escape the record or silently
        # resolve to nothing.
        segments = key.split(".")
        if key.startswith(".") or key.startswith("$") or any(not part for part in segments):
            raise DataQueryError("WHERE_INVALID", f"Unsafe filter field: {key}")
        if any(part.startswith("$") for part in segments):
            raise DataQueryError("WHERE_INVALID", f"Unsafe filter field: {key}")
        if isinstance(raw_value, dict) and raw_value:
            op_map = {_OP_ALIASES.get(str(op), str(op)): value for op, value in raw_value.items()}
            if all(op in FILTER_OPS for op in op_map):
                normalized[key] = op_map
                continue
        normalized[key] = raw_value
    return normalized


def normalize_fields(fields: Optional[Sequence[Any]]) -> Optional[List[str]]:
    if fields is None:
        return None
    if not isinstance(fields, (list, tuple)):
        raise DataQueryError("FIELDS_INVALID", "fields must be a list of field names")
    cleaned: List[str] = []
    for item in fields:
        name = str(item or "").strip()
        if not name:
            continue
        cleaned.append(name)
    if not cleaned:
        return []
    return cleaned[:40]


def normalize_limit(raw: Any) -> int:
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return DEFAULT_QUERY_LIMIT
    if value <= 0:
        return DEFAULT_QUERY_LIMIT
    return min(value, MAX_QUERY_LIMIT)


def normalize_query(query: Any) -> DataQuery:
    if isinstance(query, DataQuery):
        payload = query.model_dump()
    elif isinstance(query, dict):
        payload = dict(query)
    else:
        raise DataQueryError("QUERY_INVALID", "query must be an object")

    collection = validate_collection_name(payload.get("collection") or payload.get("name"))
    order = _normalize_order(payload.get("order"))
    if not order:
        order = [("updated_at", "desc")]
    cursor = payload.get("cursor")
    return DataQuery(
        collection=collection,
        where=normalize_where(payload.get("where")),
        fields=normalize_fields(payload.get("fields")),
        order=order,
        limit=normalize_limit(payload.get("limit")),
        cursor=str(cursor) if cursor not in (None, "") else None,
    )


def _values(value: Any) -> List[Any]:
    if isinstance(value, (list, tuple)):
        return list(value)
    return [value]


def _compare(left: Any, op: str, right: Any) -> bool:
    if op == "eq":
        return left == right
    if op == "ne":
        return left != right
    if op == "exists":
        return (left is not None) == bool(right)
    if op == "in":
        return left in _values(right)
    if op == "nin":
        return left not in _values(right)
    if op == "like":
        needle = str(right).casefold().replace("%", "")
        return needle in str(left if left is not None else "").casefold()
    if left is None or right is None:
        return False
    try:
        if op == "gt":
            return left > right
        if op == "gte":
            return left >= right
        if op == "lt":
            return left < right
        if op == "lte":
            return left <= right
    except TypeError:
        return False
    return False


def record_matches(record: Dict[str, Any], where: Dict[str, Any]) -> bool:
    """True when a record satisfies every filter entry.

    A key may be a dot path (``"doc.lang"``) so a nested field is filterable
    without flattening the record; a raw ``$op`` map is accepted as well as the
    normalized one, because a caller filtering an already-loaded record does not
    pass through ``normalize_where``.  A missing path never matches.
    """
    for key, expected in where.items():
        text = str(key or "")
        if text.startswith(".") or text.startswith("$") or any(not part for part in text.split(".")):
            raise DataQueryError("WHERE_INVALID", f"Unsafe filter field: {text}")
        if "." in text:
            found, actual = resolve_field_path(record, text)
            if not found:
                return False
        else:
            actual = record.get(text)
        if isinstance(expected, dict) and expected:
            op_map = {_OP_ALIASES.get(str(op), str(op)): value for op, value in expected.items()}
            if all(op in FILTER_OPS for op in op_map):
                for op, value in op_map.items():
                    if not _compare(actual, op, value):
                        return False
                continue
        if actual != expected:
            return False
    return True


def apply_projection(record: Dict[str, Any], fields: Optional[List[str]]) -> Dict[str, Any]:
    """Project a record onto ``fields``.

    A field may be a dot path (``"doc.phase"``, ``"doc.moves.0.phase"``), which
    is resolved through nested dicts and numeric list indexes.  Fields sharing a
    prefix merge into one nested object; a path that does not exist is skipped
    instead of producing a null.  ``id`` is included by default unless the
    caller listed it explicitly.
    """
    if fields is None:
        return dict(record)
    projected: Dict[str, Any] = {}
    if "id" not in fields and "id" in record:
        projected["id"] = record["id"]
    for field_name in fields:
        text = str(field_name or "").strip()
        if not text:
            continue
        if text in record:
            projected[text] = record[text]
            continue
        if "." not in text:
            continue
        found, value = resolve_field_path(record, text)
        if not found:
            continue
        _assign_field_path(projected, text, value)
    return projected


def project_fields(record: Any, fields: Optional[List[str]]) -> Any:
    """Public projection helper shared by ``db.query`` and the inspection tools.

    Non-dict values are returned unchanged so a caller can project a mixed list
    without type-checking every row.
    """
    if not isinstance(record, dict):
        return record
    return apply_projection(record, fields)


def resolve_field_path(record: Any, path: str) -> Tuple[bool, Any]:
    """Resolve a dot path through dicts and numeric list indexes."""
    current: Any = record
    for part in path.split("."):
        if current is None:
            return False, None
        if isinstance(current, dict):
            if part not in current:
                return False, None
            current = current[part]
            continue
        if isinstance(current, (list, tuple)):
            try:
                index = int(part)
            except (TypeError, ValueError):
                return False, None
            if index < 0 or index >= len(current):
                return False, None
            current = current[index]
            continue
        return False, None
    return True, current


def _assign_field_path(projected: Dict[str, Any], path: str, value: Any) -> None:
    """Write ``value`` at ``path`` inside the projected object."""
    parts = path.split(".")
    target: Any = projected
    for part in parts[:-1]:
        existing = target.get(part)
        if isinstance(existing, dict):
            target = existing
            continue
        child: Dict[str, Any] = {}
        target[part] = child
        target = child
    target[parts[-1]] = value


def sort_records(records: List[Dict[str, Any]], order: List[Tuple[str, str]]) -> List[Dict[str, Any]]:
    ordered = list(records)
    for field_name, direction in reversed(order):
        ordered.sort(
            key=lambda record, name=field_name: _sort_key(record.get(name)),
            reverse=direction == "desc",
        )
    return ordered


def _sort_key(value: Any) -> Tuple[int, str]:
    if value is None:
        return (0, "")
    if isinstance(value, bool):
        return (1, "1" if value else "0")
    if isinstance(value, (int, float)):
        return (1, f"{value:020.6f}")
    return (1, str(value))


def encode_cursor(order_values: Sequence[Any], after_id: str) -> str:
    payload = json.dumps({"v": list(order_values), "id": str(after_id)}, ensure_ascii=False, separators=(",", ":"))
    return base64.urlsafe_b64encode(payload.encode("utf-8")).decode("ascii")


def decode_cursor(cursor: Optional[str]) -> Optional[Tuple[List[Any], str]]:
    if not cursor:
        return None
    try:
        payload = json.loads(base64.urlsafe_b64decode(str(cursor).encode("ascii")).decode("utf-8"))
    except Exception as exc:  # noqa: BLE001 - any decode failure is a bad cursor
        raise DataQueryError("CURSOR_INVALID", "cursor is not a valid page token") from exc
    values = payload.get("v")
    after_id = payload.get("id")
    if not isinstance(values, list) or not isinstance(after_id, str):
        raise DataQueryError("CURSOR_INVALID", "cursor is not a valid page token")
    return values, after_id


def query_hash(query: DataQuery) -> str:
    import hashlib

    payload = json.dumps(
        {
            "collection": query.collection,
            "where": query.where,
            "fields": query.fields,
            "order": [list(item) for item in query.order],
            "limit": query.limit,
        },
        sort_keys=True,
        ensure_ascii=True,
        default=str,
    )
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()


def quoted_identifier(value: str) -> str:
    """Conservative quoting for adapters that interpolate a field name."""
    return quote(value, safe="")
