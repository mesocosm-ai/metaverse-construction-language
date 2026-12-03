"""Data store port and the ``db`` facade exposed to MCS methods.

The SDK does not ship a database.  A host supplies a :class:`DataStorePort`
implementation; the reference host uses :class:`InMemoryDataStore` and the
desktop app supplies one backed by its own database.  ``self.data`` stays for
small configuration documents, while ``db`` is the path for large collections.

Every write goes through :class:`DbFacade`, which validates the query contract,
records :class:`DataRecordChange` entries for the host's change log and client
incremental update, and never lets page code see an adapter-specific object.
"""

from __future__ import annotations

from contextlib import contextmanager
from typing import Any, Dict, Iterable, Iterator, List, Optional, Protocol, Sequence, Tuple

from ...domain.contract.data import (
    MAX_BATCH_OPERATIONS,
    DataPage,
    DataQuery,
    DataQueryError,
    DataRecordChange,
    DataStoreError,
    DataStoreUnavailable,
    RecordConflict,
    RecordNotFound,
    CollectionNotFound,
    apply_projection,
    decode_cursor,
    encode_cursor,
    normalize_query,
    normalize_where,
    query_hash,
    record_matches,
    sort_records,
    validate_collection_name,
)

DEFAULT_RECORD_VERSION_KEY = "_version"


class DataStorePort(Protocol):
    """Minimal storage surface every adapter must implement.

    Implementations apply writes eagerly to their own unit of work (a database
    session, an in-memory map) and let the host commit once per MCS method.
    """

    def query(self, query: DataQuery) -> DataPage: ...

    def get(self, collection: str, record_id: str) -> Optional[Dict[str, Any]]: ...

    def count(self, collection: str, where: Dict[str, Any]) -> int: ...

    def insert(self, collection: str, record: Dict[str, Any]) -> Dict[str, Any]: ...

    def update(
        self,
        collection: str,
        record_id: str,
        patch: Dict[str, Any],
        expected_version: Optional[int] = None,
    ) -> Dict[str, Any]: ...

    def delete(self, collection: str, record_id: str) -> bool: ...

    def collections(self) -> List[str]: ...


class QueryResult(list):
    """A page of rows that still carries its page token.

    It subclasses ``list`` so a method can return it directly and the runtime
    serializes it as a JSON array; ``next_cursor``/``total`` stay available for
    code that needs cursor pagination.
    """

    def __init__(
        self,
        rows: Iterable[Dict[str, Any]],
        *,
        collection: str = "",
        next_cursor: Optional[str] = None,
        total: Optional[int] = None,
    ) -> None:
        super().__init__(rows)
        self.collection = collection
        self.next_cursor = next_cursor
        self.total = total

    @property
    def rows(self) -> List[Dict[str, Any]]:
        return list(self)

    def as_dict(self) -> Dict[str, Any]:
        return {
            "collection": self.collection,
            "rows": list(self),
            "next_cursor": self.next_cursor,
            "total": self.total,
        }


class InMemoryDataStore:
    """Reference adapter: dict-backed collections with cursor pagination."""

    def __init__(self, collections: Optional[Dict[str, Dict[str, Dict[str, Any]]]] = None) -> None:
        self._collections: Dict[str, Dict[str, Dict[str, Any]]] = {
            name: {str(key): self._seed_record(value) for key, value in records.items()}
            for name, records in (collections or {}).items()
        }
        self._versions: Dict[Tuple[str, str], int] = {}
        # Reference-host workloads repeat the same list query (initial load,
        # pagination, polling).  Cache the page for one collection revision so a
        # repeat costs O(page) instead of another full scan/sort.
        self._revisions: Dict[str, int] = {}
        self._query_cache: Dict[Tuple[str, int, str], DataPage] = {}

    # -- reads ---------------------------------------------------------
    def query(self, query: DataQuery) -> DataPage:
        normalized = normalize_query(query)
        cache_key = None
        if not normalized.cursor:
            cache_key = (
                normalized.collection,
                self._revisions.get(normalized.collection, 0),
                query_hash(normalized),
            )
            cached = self._query_cache.get(cache_key)
            if cached is not None:
                return DataPage(
                    collection=cached.collection,
                    rows=[dict(row) for row in cached.rows],
                    next_cursor=cached.next_cursor,
                    total=cached.total,
                )
        records = self._records(normalized.collection)
        # Keep references while filtering/sorting; only the returned page needs
        # copies.  The old implementation copied every matching record first.
        matched = [
            record
            for record in records.values()
            if record_matches(record, normalized.where)
        ]
        ordered = sort_records(matched, normalized.order)
        start = 0
        if normalized.cursor:
            cursor_values, after_id = decode_cursor(normalized.cursor) or ([], "")
            for index, record in enumerate(ordered):
                if str(record.get("id")) == after_id:
                    start = index + 1
                    break
            else:
                start = len(ordered)
            _ = cursor_values
        page = ordered[start : start + normalized.limit]
        next_cursor = None
        if start + normalized.limit < len(ordered) and page:
            last = page[-1]
            next_cursor = encode_cursor([last.get(name) for name, _ in normalized.order], str(last.get("id")))
        result = DataPage(
            collection=normalized.collection,
            rows=[apply_projection(record, normalized.fields) for record in page],
            next_cursor=next_cursor,
            total=len(ordered),
        )
        if cache_key is not None:
            if len(self._query_cache) >= 128:
                self._query_cache.pop(next(iter(self._query_cache)))
            self._query_cache[cache_key] = DataPage(
                collection=result.collection,
                rows=[dict(row) for row in result.rows],
                next_cursor=result.next_cursor,
                total=result.total,
            )
        return result

    def get(self, collection: str, record_id: str) -> Optional[Dict[str, Any]]:
        record = self._records(validate_collection_name(collection)).get(str(record_id))
        return dict(record) if record is not None else None

    def count(self, collection: str, where: Dict[str, Any]) -> int:
        records = self._records(validate_collection_name(collection))
        normalized = normalize_where(where)
        return sum(1 for record in records.values() if record_matches(record, normalized))

    def collections(self) -> List[str]:
        return sorted(self._collections.keys())

    # -- writes --------------------------------------------------------
    def insert(self, collection: str, record: Dict[str, Any]) -> Dict[str, Any]:
        name = validate_collection_name(collection)
        if not isinstance(record, dict):
            raise DataStoreError("RECORD_INVALID", "insert requires an object")
        payload = dict(record)
        record_id = str(payload.get("id") or "").strip()
        if not record_id:
            raise DataStoreError("RECORD_ID_REQUIRED", "insert requires a non-empty id")
        records = self._records(name)
        if record_id in records:
            raise DataStoreError(
                "RECORD_EXISTS",
                f"Record already exists: {name}/{record_id}",
                collection=name,
                record_id=record_id,
            )
        payload["id"] = record_id
        payload[DEFAULT_RECORD_VERSION_KEY] = 1
        records[record_id] = payload
        self._versions[(name, record_id)] = 1
        self._bump(name)
        return dict(payload)

    def update(
        self,
        collection: str,
        record_id: str,
        patch: Dict[str, Any],
        expected_version: Optional[int] = None,
    ) -> Dict[str, Any]:
        name = validate_collection_name(collection)
        records = self._records(name)
        current = records.get(str(record_id))
        if current is None:
            raise RecordNotFound(name, str(record_id))
        actual = int(current.get(DEFAULT_RECORD_VERSION_KEY) or 1)
        if expected_version is not None and int(expected_version) != actual:
            raise RecordConflict(name, str(record_id), expected_version, actual, dict(current))
        payload = dict(patch or {})
        payload["id"] = str(record_id)
        payload[DEFAULT_RECORD_VERSION_KEY] = actual + 1
        merged = {**current, **payload}
        records[str(record_id)] = merged
        self._versions[(name, str(record_id))] = actual + 1
        self._bump(name)
        return dict(merged)

    def delete(self, collection: str, record_id: str) -> bool:
        name = validate_collection_name(collection)
        records = self._records(name)
        deleted = records.pop(str(record_id), None) is not None
        if deleted:
            self._bump(name)
        return deleted

    # -- internals -----------------------------------------------------
    def _bump(self, collection: str) -> None:
        self._revisions[collection] = self._revisions.get(collection, 0) + 1
        for key in [item for item in self._query_cache if item[0] == collection]:
            self._query_cache.pop(key, None)

    def _records(self, collection: str) -> Dict[str, Dict[str, Any]]:
        name = validate_collection_name(collection)
        return self._collections.setdefault(name, {})

    def snapshot(self) -> Dict[str, Dict[str, Dict[str, Any]]]:
        return {
            name: {key: dict(value) for key, value in records.items()}
            for name, records in self._collections.items()
        }

    def restore(self, snapshot: Dict[str, Dict[str, Dict[str, Any]]]) -> None:
        self._collections = {
            name: {str(key): dict(value) for key, value in records.items()}
            for name, records in snapshot.items()
        }

    @staticmethod
    def _seed_record(value: Dict[str, Any]) -> Dict[str, Any]:
        record = dict(value)
        record.setdefault(DEFAULT_RECORD_VERSION_KEY, 1)
        return record


class DbFacade:
    """The ``db`` object MCS methods call.

    It validates arguments, applies writes through the adapter and records every
    change so the host can persist only what changed.
    """

    def __init__(
        self,
        store: Optional[DataStorePort],
        *,
        change_sink: Optional[List[DataRecordChange]] = None,
        touched_collections: Optional[set] = None,
        max_operations: int = 10_000,
    ) -> None:
        self._store = store
        self._changes = change_sink if change_sink is not None else []
        self._touched = touched_collections if touched_collections is not None else set()
        self._operations = 0
        self._max_operations = max_operations
        self._tx_depth = 0

    # -- availability --------------------------------------------------
    @property
    def available(self) -> bool:
        return self._store is not None

    def _require_store(self) -> DataStorePort:
        if self._store is None:
            raise DataStoreUnavailable()
        return self._store

    def _count_operation(self) -> None:
        self._operations += 1
        if self._operations > self._max_operations:
            raise DataStoreError(
                "DATA_OPERATION_BUDGET_EXCEEDED",
                f"One method performed more than {self._max_operations} data operations",
            )

    def _record(self, change: DataRecordChange) -> None:
        self._changes.append(change)
        self._touched.add(change.collection)

    # -- reads ---------------------------------------------------------
    def query(
        self,
        collection: str,
        where: Optional[Dict[str, Any]] = None,
        fields: Optional[Sequence[str]] = None,
        order: Optional[Sequence[Any]] = None,
        limit: Optional[int] = None,
        cursor: Optional[str] = None,
    ) -> QueryResult:
        self._count_operation()
        store = self._require_store()
        page = store.query(
            normalize_query(
                {
                    "collection": collection,
                    "where": where or {},
                    "fields": list(fields) if fields is not None else None,
                    "order": list(order) if order else None,
                    "limit": limit if limit is not None else None,
                    "cursor": cursor,
                }
            )
        )
        self._touched.add(page.collection)
        return QueryResult(
            page.rows,
            collection=page.collection,
            next_cursor=page.next_cursor,
            total=page.total,
        )

    def get(self, collection: str, record_id: str) -> Optional[Dict[str, Any]]:
        self._count_operation()
        store = self._require_store()
        self._touched.add(validate_collection_name(collection))
        return store.get(collection, str(record_id))

    def count(self, collection: str, where: Optional[Dict[str, Any]] = None) -> int:
        self._count_operation()
        store = self._require_store()
        self._touched.add(validate_collection_name(collection))
        return store.count(collection, normalize_where(where or {}))

    def collections(self) -> List[str]:
        return list(self._require_store().collections())

    def exists(self, collection: str, record_id: str) -> bool:
        return self.get(collection, record_id) is not None

    # -- writes --------------------------------------------------------
    def insert(self, collection: str, record: Dict[str, Any]) -> Dict[str, Any]:
        self._count_operation()
        store = self._require_store()
        stored = store.insert(collection, record)
        self._record(
            DataRecordChange(
                collection=validate_collection_name(collection),
                op="insert",
                record_id=str(stored.get("id")),
                version=int(stored.get(DEFAULT_RECORD_VERSION_KEY) or 1),
                patch=stored,
            )
        )
        return stored

    def update(
        self,
        collection: str,
        record_id: str,
        patch: Dict[str, Any],
        expected_version: Optional[int] = None,
    ) -> Dict[str, Any]:
        self._count_operation()
        store = self._require_store()
        stored = store.update(collection, str(record_id), patch, expected_version)
        self._record(
            DataRecordChange(
                collection=validate_collection_name(collection),
                op="update",
                record_id=str(record_id),
                version=int(stored.get(DEFAULT_RECORD_VERSION_KEY) or 0),
                patch=dict(patch or {}),
            )
        )
        return stored

    def upsert(
        self,
        collection: str,
        record: Dict[str, Any],
        expected_version: Optional[int] = None,
    ) -> Dict[str, Any]:
        record_id = str((record or {}).get("id") or "")
        if not record_id:
            return self.insert(collection, record)
        store = self._require_store()
        if store.get(collection, record_id) is None:
            return self.insert(collection, record)
        payload = dict(record)
        payload.pop("id", None)
        return self.update(collection, record_id, payload, expected_version)

    def delete(self, collection: str, record_id: str) -> bool:
        self._count_operation()
        store = self._require_store()
        deleted = store.delete(collection, str(record_id))
        if deleted:
            self._record(
                DataRecordChange(
                    collection=validate_collection_name(collection),
                    op="delete",
                    record_id=str(record_id),
                )
            )
        return deleted

    def batch(self, operations: Sequence[Dict[str, Any]]) -> List[Any]:
        if not isinstance(operations, (list, tuple)):
            raise DataQueryError("BATCH_INVALID", "batch requires a list of operations")
        if len(operations) > MAX_BATCH_OPERATIONS:
            raise DataQueryError(
                "BATCH_TOO_LARGE",
                f"batch accepts at most {MAX_BATCH_OPERATIONS} operations",
            )
        results: List[Any] = []
        for operation in operations:
            if not isinstance(operation, dict):
                raise DataQueryError("BATCH_INVALID", "each batch operation must be an object")
            op = str(operation.get("op") or operation.get("operation") or "").strip().lower()
            collection = str(operation.get("collection") or "")
            if op == "insert":
                results.append(self.insert(collection, operation.get("doc") or operation.get("record") or {}))
            elif op == "update":
                results.append(
                    self.update(
                        collection,
                        str(operation.get("id") or ""),
                        operation.get("patch") or operation.get("doc") or {},
                        operation.get("expected_version"),
                    )
                )
            elif op == "delete":
                results.append(self.delete(collection, str(operation.get("id") or "")))
            elif op == "upsert":
                results.append(self.upsert(collection, operation.get("doc") or operation.get("record") or {}))
            elif op == "get":
                results.append(self.get(collection, str(operation.get("id") or "")))
            else:
                raise DataQueryError("BATCH_INVALID", f"Unsupported batch operation: {op or '<empty>'}")
        return results

    @contextmanager
    def tx(self) -> Iterator["DbFacade"]:
        """Group writes for one method.

        The host already runs one MCS method inside one storage transaction, so
        this is a scoped marker rather than a second commit boundary; it exists
        so method code reads naturally and future adapters can nest savepoints.
        """
        self._tx_depth += 1
        try:
            yield self
        finally:
            self._tx_depth -= 1

    # -- host-facing ---------------------------------------------------
    def changes(self) -> List[DataRecordChange]:
        return list(self._changes)

    def touched_collections(self) -> List[str]:
        return sorted(self._touched)
