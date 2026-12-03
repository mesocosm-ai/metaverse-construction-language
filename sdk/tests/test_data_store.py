import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(__file__))))

from mcl_sdk.application.runtime.datastore import (
    DataStoreUnavailable,
    DbFacade,
    InMemoryDataStore,
    QueryResult,
)
from mcl_sdk.domain.contract.data import (
    DataQueryError,
    RecordConflict,
    RecordNotFound,
    decode_cursor,
    encode_cursor,
    normalize_query,
    record_matches,
    sort_records,
)


def _seed() -> InMemoryDataStore:
    return InMemoryDataStore(
        {
            "kb_nodes": {
                f"n{index}": {
                    "id": f"n{index}",
                    "name": f"node-{index}",
                    "parent_id": "root" if index < 3 else "n0",
                    "type": "file" if index % 2 else "folder",
                    "updated_at": f"2026-01-{index + 1:02d}",
                    "body": "x" * 100,
                }
                for index in range(6)
            }
        }
    )


class DataContractTests(unittest.TestCase):
    def test_normalize_query_defaults_and_bounds(self) -> None:
        query = normalize_query({"collection": "kb_nodes"})
        self.assertEqual(query.limit, 50)
        self.assertEqual(query.order, [("updated_at", "desc")])
        self.assertEqual(normalize_query({"collection": "kb_nodes", "limit": 10_000}).limit, 500)
        self.assertEqual(
            normalize_query({"collection": "kb_nodes", "where": {"parent_id": {"$eq": "root"}}}).where,
            {"parent_id": {"eq": "root"}},
        )

    def test_invalid_queries_are_rejected(self) -> None:
        for payload in (
            {"collection": ""},
            {"collection": "../etc"},
            {"collection": "kb_nodes", "order": [("name", "sideways")]},
            {"collection": "kb_nodes", "where": {"$bad": 1}},
        ):
            with self.assertRaises(DataQueryError):
                normalize_query(payload)

    def test_filter_matching(self) -> None:
        record = {"name": "Report", "size": 10}
        self.assertTrue(record_matches(record, {"name": "Report"}))
        self.assertFalse(record_matches(record, {"name": "reports"}))
        self.assertTrue(record_matches(record, {"name": {"like": "port"}}))
        self.assertTrue(record_matches(record, {"size": {"gte": 10}}))
        self.assertFalse(record_matches(record, {"size": {"lt": 10}}))

    def test_sorting_is_stable_for_mixed_types(self) -> None:
        rows = [{"n": 3}, {"n": None}, {"n": 1}]
        self.assertEqual([row["n"] for row in sort_records(rows, [("n", "asc")])], [None, 1, 3])

    def test_cursor_round_trip(self) -> None:
        cursor = encode_cursor(["2026-01-01", "n1"], "n1")
        self.assertEqual(decode_cursor(cursor), (["2026-01-01", "n1"], "n1"))
        with self.assertRaises(DataQueryError):
            decode_cursor("not-a-cursor")


class InMemoryDataStoreTests(unittest.TestCase):
    def test_query_paginates_with_cursor(self) -> None:
        store = _seed()
        first = store.query(normalize_query({"collection": "kb_nodes", "limit": 2, "order": [("updated_at", "asc")]}))
        self.assertEqual(len(first.rows), 2)
        self.assertEqual(first.total, 6)
        self.assertIsNotNone(first.next_cursor)
        second = store.query(
            normalize_query(
                {"collection": "kb_nodes", "limit": 2, "order": [("updated_at", "asc")], "cursor": first.next_cursor}
            )
        )
        self.assertNotEqual([row["id"] for row in first.rows], [row["id"] for row in second.rows])

    def test_projection_keeps_id(self) -> None:
        store = _seed()
        page = store.query(normalize_query({"collection": "kb_nodes", "fields": ["name"], "limit": 1}))
        self.assertEqual(set(page.rows[0].keys()), {"id", "name"})

    def test_optimistic_version_conflict(self) -> None:
        store = _seed()
        updated = store.update("kb_nodes", "n1", {"name": "renamed"}, expected_version=1)
        self.assertEqual(updated["name"], "renamed")
        self.assertEqual(updated["_version"], 2)
        with self.assertRaises(RecordConflict):
            store.update("kb_nodes", "n1", {"name": "again"}, expected_version=1)
        with self.assertRaises(RecordNotFound):
            store.update("kb_nodes", "missing", {"name": "x"})

    def test_insert_requires_unique_id(self) -> None:
        store = _seed()
        with self.assertRaises(Exception):
            store.insert("kb_nodes", {"id": "n1", "name": "dup"})
        with self.assertRaises(Exception):
            store.insert("kb_nodes", {"name": "no id"})


class DbFacadeTests(unittest.TestCase):
    def test_without_store_reports_structured_error(self) -> None:
        facade = DbFacade(None)
        self.assertFalse(facade.available)
        with self.assertRaises(DataStoreUnavailable):
            facade.query("kb_nodes")

    def test_query_returns_list_compatible_result(self) -> None:
        facade = DbFacade(_seed())
        result = facade.query("kb_nodes", where={"parent_id": "root"}, fields=["name"], limit=2)
        self.assertIsInstance(result, QueryResult)
        self.assertIsInstance(result, list)
        self.assertEqual(len(result), 2)
        self.assertIsNotNone(result.next_cursor)
        self.assertEqual(result.total, 3)
        self.assertEqual(set(result[0].keys()), {"id", "name"})

    def test_changes_are_recorded_for_hosts(self) -> None:
        facade = DbFacade(_seed())
        facade.insert("kb_nodes", {"id": "new", "name": "n", "parent_id": "root"})
        facade.update("kb_nodes", "new", {"name": "renamed"})
        facade.delete("kb_nodes", "new")
        self.assertEqual([change.op for change in facade.changes()], ["insert", "update", "delete"])
        self.assertEqual(facade.touched_collections(), ["kb_nodes"])
        self.assertEqual(facade.changes()[1].version, 2)

    def test_batch_applies_in_order(self) -> None:
        facade = DbFacade(_seed())
        results = facade.batch(
            [
                {"op": "insert", "collection": "kb_nodes", "doc": {"id": "b1", "name": "a"}},
                {"op": "update", "collection": "kb_nodes", "id": "b1", "patch": {"name": "b"}},
                {"op": "get", "collection": "kb_nodes", "id": "b1"},
            ]
        )
        self.assertEqual(results[2]["name"], "b")

    def test_count_and_collections(self) -> None:
        facade = DbFacade(_seed())
        self.assertEqual(facade.count("kb_nodes", {"parent_id": "root"}), 3)
        self.assertEqual(facade.collections(), ["kb_nodes"])


if __name__ == "__main__":
    unittest.main()

    def test_query_cache_invalidates_on_write(self) -> None:
        store = _seed()
        query = normalize_query({"collection": "kb_nodes", "limit": 50, "order": [("updated_at", "desc")]})
        first = store.query(query)
        self.assertEqual(first.total, 6)
        second = store.query(query)
        self.assertEqual(second.total, 6)
        # A write must invalidate the cached page for this collection.
        store.insert("kb_nodes", {
            "id": "n6", "name": "node-6", "parent_id": "root", "type": "file", "updated_at": "2026-02-01"
        })
        refreshed = store.query(query)
        self.assertEqual(refreshed.total, 7)
        self.assertIn("n6", [row["id"] for row in refreshed.rows])

    def test_cached_rows_are_isolated_copies(self) -> None:
        store = _seed()
        query = normalize_query({"collection": "kb_nodes", "limit": 1})
        first = store.query(query)
        first.rows[0]["name"] = "mutated"
        second = store.query(query)
        self.assertNotEqual(second.rows[0]["name"], "mutated")
