import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(__file__))))

from mcl_sdk.application.compiler.orchestrator import CompileOrchestrator, CompileRequest
from mcl_sdk.application.runtime.executor import MCSExecutionRuntime, ServiceFallbackManager
from mcl_sdk.application.runtime.datastore import InMemoryDataStore
from mcl_sdk.domain.contract.schema import LanguageType
from mcl_sdk.infrastructure.repository.snapshot_repo import SnapshotRepository

MCS_SOURCE = """def bump_report:
    @flow:
        self.data["reports"]["count"] = self.data["reports"].get("count", 0) + 1
        return {"count": self.data["reports"]["count"]}

def read_only_big:
    @flow:
        return {"rows": len(self.data["content_entries"])}

def open_detail:
    @flow:
        self.navigate("/sub_pages/kb/detail", {"id": self.data["selected_id"]})
        return {"ok": True}

def go_back:
    @flow:
        self.back()
        return {"ok": True}

def add_node:
    @flow:
        db.insert("kb_nodes", {"id": "n2", "name": "new"})
        return {"inserted": True}

def list_nodes:
    @flow:
        page = db.query("kb_nodes", where={"parent_id": "root"}, fields=["name"], limit=2)
        return {"rows": list(page), "next": page.next_cursor, "total": page.total}

def broken_db:
    @flow:
        db.update("kb_nodes", "missing", {"name": "x"})
        return {"unreachable": True}

def assign_whole_document:
    @flow:
        self.data = {"reports": {"count": 9}}
        return {"ok": True}

def mutate_then_assign:
    @flow:
        data = self.data
        data["reports"]["count"] = 5
        self.data = data
        return {"ok": True}

def clear_document:
    @flow:
        self.data = {}
        return {"ok": True}
"""


class ExecutorDataTests(unittest.TestCase):
    def setUp(self) -> None:
        self.orchestrator = CompileOrchestrator()
        self.repo = SnapshotRepository()
        snapshot = self.orchestrator.compile(
            CompileRequest(
                source_code=MCS_SOURCE,
                language_type=LanguageType.MCS,
                contract_version="2.0.0",
                profile_name="strict",
                target="browser",
            )
        )
        self.repo.save(snapshot)
        self.snapshot_id = snapshot.snapshot_id
        self.runtime = MCSExecutionRuntime(ServiceFallbackManager(), self.repo)
        self.store = InMemoryDataStore(
            {"kb_nodes": {"n1": {"id": "n1", "name": "root-child", "parent_id": "root"}}}
        )

    def _execute(self, method: str, space_data=None, **kwargs):
        return self.runtime.execute(
            self.snapshot_id,
            method,
            {},
            space_data if space_data is not None else {},
            data_store=self.store,
            **kwargs,
        )

    def test_write_reports_only_changed_roots(self) -> None:
        result = self._execute(
            "bump_report",
            {"reports": {"count": 1}, "content_entries": [{"id": "a", "body": "x" * 50}]},
        )
        self.assertTrue(result.is_success, result.structured_error)
        self.assertEqual(result.space_data_patch, {"reports": {"count": 2}})
        self.assertEqual(result.removed_roots, [])
        self.assertTrue(result.is_data_dirty)
        self.assertIsNone(result.space_data, "full document must be opt-in")

    def test_read_only_method_does_not_report_changes(self) -> None:
        result = self._execute("read_only_big", {"content_entries": [{"id": "a"}]})
        self.assertTrue(result.is_success)
        self.assertEqual(result.space_data_patch, {})
        self.assertFalse(result.is_data_dirty)

    def test_whole_document_assignment_reports_patch_and_removals(self) -> None:
        result = self._execute(
            "assign_whole_document",
            {"reports": {"count": 1}, "unused": {"blob": "x"}},
        )
        self.assertTrue(result.is_success, result.structured_error)
        self.assertEqual(result.space_data_patch, {"reports": {"count": 9}})
        self.assertEqual(result.removed_roots, ["unused"])
        self.assertTrue(result.is_data_dirty)

    def test_mutate_then_assign_keeps_the_inplace_change(self) -> None:
        result = self._execute(
            "mutate_then_assign",
            {"reports": {"count": 1}},
        )
        self.assertTrue(result.is_success, result.structured_error)
        self.assertEqual(result.space_data_patch, {"reports": {"count": 5}})
        self.assertTrue(result.is_data_dirty)

    def test_clear_document_reports_removed_roots(self) -> None:
        result = self._execute("clear_document", {"a": 1, "b": 2})
        self.assertTrue(result.is_success, result.structured_error)
        self.assertEqual(result.space_data_patch, {})
        self.assertEqual(result.removed_roots, ["a", "b"])
        self.assertTrue(result.is_data_dirty)

    def test_full_space_data_is_opt_in(self) -> None:
        result = self._execute(
            "read_only_big",
            {"content_entries": [{"id": "a"}], "other": 1},
            full_space_data=True,
        )
        self.assertEqual(result.space_data, {"content_entries": [{"id": "a"}], "other": 1})

    def test_navigate_emits_client_action(self) -> None:
        result = self._execute(
            "open_detail",
            {"selected_id": "n1"},
            route={"path": "/sub_pages/kb", "query": {}},
        )
        self.assertTrue(result.is_success)
        self.assertEqual(
            result.client_actions,
            [
                {
                    "type": "navigate",
                    "path": "/sub_pages/kb/detail",
                    "query": {"id": "n1"},
                    "replace": False,
                }
            ],
        )

    def test_back_emits_client_action(self) -> None:
        result = self._execute("go_back")
        self.assertEqual(result.client_actions, [{"type": "navigate", "back": True}])

    def test_db_insert_records_change_and_skips_space_data(self) -> None:
        result = self._execute("add_node", {"unrelated": 1})
        self.assertTrue(result.is_success, result.structured_error)
        self.assertEqual([change["op"] for change in result.record_changes], ["insert"])
        self.assertEqual(result.record_changes[0]["collection"], "kb_nodes")
        self.assertEqual(result.touched_collections, ["kb_nodes"])
        self.assertEqual(result.space_data_patch, {})

    def test_db_query_returns_rows_and_cursor(self) -> None:
        result = self._execute("list_nodes")
        self.assertTrue(result.is_success, result.structured_error)
        payload = result.method_return_data
        self.assertEqual(payload["total"], 1)
        self.assertEqual(payload["rows"][0]["name"], "root-child")

    def test_db_failure_returns_structured_error(self) -> None:
        result = self._execute("broken_db")
        self.assertFalse(result.is_success)
        self.assertEqual(result.structured_error.error_code, "RECORD_NOT_FOUND")
        self.assertEqual(result.structured_error.error_message, "Record not found: kb_nodes/missing")

    def test_db_without_store_reports_structured_error(self) -> None:
        result = self.runtime.execute(self.snapshot_id, "add_node", {}, {})
        self.assertFalse(result.is_success)
        self.assertEqual(result.structured_error.error_code, "DATA_STORE_UNAVAILABLE")


class SpaceDataProxyTests(unittest.TestCase):
    def test_only_accessed_roots_are_copied(self) -> None:
        from mcl_sdk.application.runtime.executor import _SpaceDataProxy

        big = [{"id": str(index), "body": "x" * 1000} for index in range(100)]
        proxy = _SpaceDataProxy({"reports": {"count": 1}, "content_entries": big})
        proxy["reports"]["count"] = 2
        changes = proxy.changes()
        self.assertEqual(changes.changed, {"reports": {"count": 2}})
        self.assertNotIn("content_entries", proxy._snapshots)

    def test_lazy_root_loader_only_loads_requested_roots(self) -> None:
        from mcl_sdk.application.runtime.executor import _SpaceDataProxy

        loaded = []

        def loader(name):
            loaded.append(name)
            return {"value": name}

        proxy = _SpaceDataProxy({}, root_loader=loader, root_keys=["a", "b", "c"])
        self.assertEqual(proxy["b"], {"value": "b"})
        self.assertEqual(loaded, ["b"])
        self.assertIn("c", proxy)
        self.assertEqual(proxy.keys(), ["b", "a", "c"])
        self.assertEqual(proxy.changes().changed, {})

    def test_removed_root_is_reported(self) -> None:
        from mcl_sdk.application.runtime.executor import _SpaceDataProxy

        proxy = _SpaceDataProxy({"a": 1, "b": 2})
        del proxy["b"]
        changes = proxy.changes()
        self.assertEqual(changes.removed, ["b"])
        self.assertEqual(changes.changed, {})

    def test_replacing_data_keeps_dirty_semantics(self) -> None:
        from mcl_sdk.application.runtime.executor import _SpaceDataProxy

        proxy = _SpaceDataProxy({"a": 1})
        proxy.replace({"a": 1, "b": 2})
        self.assertTrue(proxy.changes())

    def _lazy_proxy(self, store):
        from mcl_sdk.application.runtime.executor import _SpaceDataProxy

        return _SpaceDataProxy(
            {},
            root_keys=store.keys(),
            root_loader=lambda name: store[name],
        )

    def test_replacing_after_inplace_mutation_reports_change(self) -> None:
        proxy = self._lazy_proxy({"a": 1, "b": 2})
        data = proxy
        data["a"] = 3
        proxy.replace(data)
        changes = proxy.changes()
        self.assertEqual(changes.changed, {"a": 3})
        self.assertEqual(changes.removed, [])

    def test_replacing_with_empty_document_removes_unloaded_roots(self) -> None:
        proxy = self._lazy_proxy({"a": 1, "b": 2})
        proxy.replace({})
        changes = proxy.changes()
        self.assertEqual(changes.removed, ["a", "b"])
        self.assertEqual(changes.changed, {})
        self.assertEqual(proxy.keys(), [])

    def test_replacing_with_partial_document_reports_changed_and_removed(self) -> None:
        proxy = self._lazy_proxy({"a": 1, "b": 2})
        proxy.replace({"a": 2})
        changes = proxy.changes()
        self.assertEqual(changes.changed, {"a": 2})
        self.assertEqual(changes.removed, ["b"])

    def test_replacing_with_identical_document_is_clean(self) -> None:
        proxy = self._lazy_proxy({"a": 1, "b": 2})
        proxy.replace({"a": 1, "b": 2})
        changes = proxy.changes()
        self.assertEqual(changes.changed, {})
        self.assertEqual(changes.removed, [])

    def test_clear_removes_unloaded_roots(self) -> None:
        proxy = self._lazy_proxy({"a": 1, "b": 2})
        proxy.clear()
        changes = proxy.changes()
        self.assertEqual(changes.removed, ["a", "b"])
        self.assertEqual(changes.changed, {})

    def test_replacing_under_overlay_tracks_only_this_assignment(self) -> None:
        proxy = self._lazy_proxy({"a": 1, "b": 2})
        proxy.begin_overlay_tracking()
        proxy.replace({"a": 5})
        self.assertEqual(proxy.overlay_keys(), ["a", "b"])
        changes = proxy.changes()
        self.assertEqual(changes.changed, {"a": 5})
        self.assertEqual(changes.removed, ["b"])


if __name__ == "__main__":
    unittest.main()
