from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from mcl_sdk.server.http import ReferenceHost, make_handler


@pytest.fixture()
def spaces_root(tmp_path: Path) -> Path:
    alpha = tmp_path / "alpha"
    alpha.mkdir()
    (alpha / "SPACE.md").write_text("---\nname: Alpha\ndescription: First Space\n---\n# Alpha\n", encoding="utf-8")
    (alpha / "main.mcl").write_text("<view>\n</view>\n", encoding="utf-8")
    beta = tmp_path / "beta"
    beta.mkdir()
    (beta / "SPACE.md").write_text("---\nname: Beta\n---\n", encoding="utf-8")
    (beta / "main.mcl").write_text("<view>\n</view>\n", encoding="utf-8")
    return tmp_path


@pytest.fixture()
def host(spaces_root: Path):
    backend = ReferenceHost(str(spaces_root))
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(backend))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", backend
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def _get(base: str, path: str) -> dict:
    with urllib.request.urlopen(base + path) as response:
        return json.loads(response.read().decode("utf-8"))


def _post(base: str, path: str, body: dict) -> dict:
    request = urllib.request.Request(
        base + path,
        data=json.dumps(body).encode("utf-8"),
        headers={"content-type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request) as response:
        return json.loads(response.read().decode("utf-8"))


def _patch(base: str, path: str, body: dict) -> dict:
    request = urllib.request.Request(
        base + path,
        data=json.dumps(body).encode("utf-8"),
        headers={"content-type": "application/json"},
        method="PATCH",
    )
    with urllib.request.urlopen(request) as response:
        return json.loads(response.read().decode("utf-8"))


def _delete(base: str, path: str) -> dict:
    request = urllib.request.Request(base + path, method="DELETE")
    with urllib.request.urlopen(request) as response:
        return json.loads(response.read().decode("utf-8"))


def test_lists_file_spaces(host):
    base, _ = host
    payload = _get(base, "/api/space/spaces")
    assert [space["path"] for space in payload["spaces"]] == ["alpha", "beta"]
    assert payload["spaces"][0]["name"] == "Alpha"


def test_start_payload_has_runtime_contract(host):
    base, _ = host
    payload = _get(base, "/api/space/spaces/alpha/runtime/start")
    assert payload["contract_version"] == "2.2.0"
    assert payload["ir_tree"]["node_type"]
    assert payload["snapshot_id"]
    assert payload["error"] == ""
    assert payload["render_host_config"]["host_type"] == "iframe"
    # Runtime V2 advertises how the Space is being executed so a space-level
    # rollback (legacy) is observable from the renderer side.
    runtime = payload["runtime"]
    assert runtime["mode"] in {"strict", "compat", "legacy"}
    assert runtime["state_patch"] in {"diff", "full"}
    assert runtime["event_dispatch"] in {"nearest", "bubble"}


def test_context_and_missing_space(host):
    base, _ = host
    context = _get(base, "/api/space/spaces/alpha/context")
    assert "# Alpha" in context["content"]
    with pytest.raises(urllib.error.HTTPError) as error:
        _get(base, "/api/space/spaces/missing/runtime/start")
    assert error.value.code == 404


def test_rename_space_updates_manifest_and_preserves_body(host, spaces_root: Path):
    base, _ = host
    payload = _patch(base, "/api/space/spaces/alpha", {"name": "Renamed: Alpha"})
    assert payload["space"] == {
        "id": "alpha",
        "path": "alpha",
        "name": "Renamed: Alpha",
        "description": "First Space",
    }
    listed = _get(base, "/api/space/spaces")
    assert listed["spaces"][0]["name"] == "Renamed: Alpha"
    manifest = (spaces_root / "alpha" / "SPACE.md").read_text(encoding="utf-8")
    assert 'name: "Renamed: Alpha"' in manifest
    assert "description: First Space" in manifest
    assert "# Alpha" in manifest

    with pytest.raises(urllib.error.HTTPError) as error:
        _patch(base, "/api/space/spaces/alpha", {"name": "   "})
    assert error.value.code == 400
    assert error.value.headers["content-type"].startswith("application/json")
    with pytest.raises(urllib.error.HTTPError) as missing:
        _patch(base, "/api/space/spaces/missing", {"name": "Nope"})
    assert missing.value.code == 404


def test_delete_space_removes_the_directory(host, spaces_root: Path):
    base, _ = host
    payload = _delete(base, "/api/space/spaces/beta")
    assert payload["deleted"] == "beta"
    assert [space["path"] for space in payload["spaces"]] == ["alpha"]
    assert not (spaces_root / "beta").exists()
    with pytest.raises(urllib.error.HTTPError) as error:
        _delete(base, "/api/space/spaces/beta")
    assert error.value.code == 404


def test_compile_diagnostics_and_schedule(host):
    base, _ = host
    compiled = _post(base, "/api/internal/mcl/compile", {
        "workspaceId": "alpha",
        "language": "MCL",
        "source": "<view>\n</view>\n",
        "contractVersion": "2.0.0",
        "profile": "strict",
    })
    assert compiled["ok"] is True
    assert compiled["snapshotId"]
    diagnostics = _post(base, "/api/internal/mcl/diagnostics", {"workspaceId": "alpha"})
    assert diagnostics["ok"] is True
    assert diagnostics["diagnostics"] == []
    created = _post(base, "/api/internal/mcl/schedule", {
        "workspaceId": "alpha", "action": "create", "taskName": "nightly", "methodName": "render",
    })
    assert created["ok"] is True
    assert len(created["tasks"]) == 1
    listed = _post(base, "/api/internal/mcl/schedule", {"workspaceId": "alpha", "action": "list"})
    assert listed["tasks"][0]["task_name"] == "nightly"


def test_runtime_get_state_and_stream(host):
    base, _ = host
    started = _get(base, "/api/space/spaces/alpha/runtime/start")
    response = _post(base, "/api/space/spaces/alpha/runtime/invoke", {
        "spaceId": "alpha",
        "methodName": "get_state",
        "inputParameters": {},
        "currentSnapshotId": started["snapshot_id"],
    })
    assert response["isSuccess"] is True
    assert isinstance(response["returnData"], dict)

    request = urllib.request.Request(
        base + "/api/space/spaces/alpha/runtime/invoke/stream",
        data=json.dumps({
            "spaceId": "alpha",
            "methodName": "get_state",
            "inputParameters": {},
            "currentSnapshotId": started["snapshot_id"],
        }).encode("utf-8"),
        headers={"content-type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request) as streamed:
        body = streamed.read().decode("utf-8")
    assert "event: complete" in body


def test_token_is_required_when_configured(spaces_root: Path):
    backend = ReferenceHost(str(spaces_root), token="secret")
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(backend))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        with pytest.raises(urllib.error.HTTPError) as error:
            _get(base, "/api/space/spaces")
        assert error.value.code == 401
        request = urllib.request.Request(
            base + "/api/space/spaces",
            headers={"x-mcl-host-token": "secret"},
        )
        with urllib.request.urlopen(request) as response:
            assert response.status == 200
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_multi_page_space_exposes_derived_pages(spaces_root: Path):
    alpha = spaces_root / "alpha"
    (alpha / "sub_pages").mkdir()
    (alpha / "sub_pages" / "kb.mcl").write_text("<view>\n[class: heading]\n    [text: \"KB\"]\n</view>\n", encoding="utf-8")
    (alpha / "sub_pages" / "kb").mkdir()
    (alpha / "sub_pages" / "kb" / "detail.mcl").write_text("<view>\n</view>\n", encoding="utf-8")
    (alpha / "assets").mkdir()
    (alpha / "assets" / "icon.mcl").write_text("<view>\n</view>\n", encoding="utf-8")
    (alpha / "main.mcs").write_text(
        "def route_info:\n"
        "    @flow:\n"
        "        return {\"path\": self.route.path, \"id\": self.route.query.get(\"id\")}\n",
        encoding="utf-8",
    )

    backend = ReferenceHost(str(spaces_root))
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(backend))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        started = _get(base, "/api/space/spaces/alpha/runtime/start")
        assert started["entry"] == "/"
        routes = [page["route"] for page in started["pages"]]
        assert routes == ["/", "/sub_pages/kb", "/sub_pages/kb/detail"]
        assert "/assets/icon" not in routes

        payload = _get(base, "/api/space/spaces/alpha/runtime/page?route=/sub_pages/kb")
        artifact = payload["artifact"]
        assert artifact["route"] == "/sub_pages/kb"
        assert artifact["source_path"] == "sub_pages/kb.mcl"
        assert artifact["ir"]
        assert artifact["page_namespace"].startswith("mcl-page-sub_pages-kb-")

        routed = _post(base, "/api/space/spaces/alpha/runtime/invoke", {
            "methodName": "route_info",
            "inputParameters": {},
            "route": "/sub_pages/kb",
            "pageQuery": {"id": "n1"},
        })
        assert routed["isSuccess"] is True
        assert routed["methodReturnData"] == {"path": "/sub_pages/kb", "id": "n1"}
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_page_compile_does_not_replace_the_entry_page(spaces_root: Path):
    alpha = spaces_root / "alpha"
    alpha.mkdir(exist_ok=True)
    (alpha / "SPACE.md").write_text("---\nname: Alpha\n---\n", encoding="utf-8")
    (alpha / "main.mcl").write_text("<view>\n[class: heading]\n    [text: \"MAIN\"]\n</view>\n", encoding="utf-8")
    (alpha / "sub_pages").mkdir(exist_ok=True)
    (alpha / "sub_pages" / "kb.mcl").write_text(
        "<view>\n[link_button]\n    {\n        \"href\": \"/sub_pages/missing\",\n        \"text\": \"stale\"\n    }\n</view>\n",
        encoding="utf-8",
    )

    backend = ReferenceHost(str(spaces_root))
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(backend))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        started = _get(base, "/api/space/spaces/alpha/runtime/start")
        entry_before = _get(base, "/api/space/spaces/alpha/runtime/page?route=/")

        compiled = _post(base, "/api/internal/mcl/compile", {
            "workspaceId": "alpha",
            "language": "MCL",
            "path": "sub_pages/kb.mcl",
        })
        assert compiled["ok"] is True
        assert compiled["snapshotId"] == ""
        codes = [item["code"] for item in compiled["diagnostics"]]
        assert "PAGE_LINK_TARGET_NOT_FOUND" in codes

        again = _get(base, "/api/space/spaces/alpha/runtime/start")
        routes = [page["route"] for page in again["pages"]]
        assert routes == ["/", "/sub_pages/kb"]
        entry_after = _get(base, "/api/space/spaces/alpha/runtime/page?route=/")
        assert entry_after["artifact"]["source_hash"] == entry_before["artifact"]["source_hash"]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_runtime_start_scopes_large_data_to_bindings(host, spaces_root: Path):
    base, _ = host
    alpha = spaces_root / "alpha"
    (alpha / "data.json").write_text(json.dumps({
        "version": 3,
        "data": {
            "used": {"value": 1},
            "unused": {"blob": "x" * 200_000},
        },
    }), encoding="utf-8")
    (alpha / "main.mcl").write_text(
        '<view>\n[text]\n    {"text": "$used.value"}\n</view>\n',
        encoding="utf-8",
    )
    (alpha / "sub_pages").mkdir()
    (alpha / "sub_pages" / "kb.mcl").write_text(
        '<view>\n[text]\n    {"text": "$used.value"}\n</view>\n',
        encoding="utf-8",
    )

    started = _get(base, "/api/space/spaces/alpha/runtime/start")
    assert started["seeded_roots"] == ["used"]
    assert "unused" not in started["initial_state"]
    assert started["data_keys"] == ["unused", "used"]

    sub_page = _get(base, "/api/space/spaces/alpha/runtime/start?route=/sub_pages/kb")
    assert sub_page["seeded_roots"] == ["used"]
    assert "unused" not in sub_page["initial_state"]
    assert sub_page["snapshot_id"] == started["snapshot_id"]

    # A second start reuses the compiled snapshot instead of recompiling.
    restarted = _get(base, "/api/space/spaces/alpha/runtime/start")
    assert restarted["snapshot_id"] == started["snapshot_id"]


def test_read_only_invoke_does_not_rewrite_data_json(host, spaces_root: Path):
    base, _ = host
    alpha = spaces_root / "alpha"
    (alpha / "data.json").write_text(json.dumps({
        "version": 4,
        "data": {"used": {"value": 1}, "unused": {"blob": "x" * 100_000}},
    }), encoding="utf-8")
    (alpha / "main.mcs").write_text(
        "def ping:\n    @flow:\n        return \"pong\"\n",
        encoding="utf-8",
    )
    started = _get(base, "/api/space/spaces/alpha/runtime/start")
    before = (alpha / "data.json").stat().st_mtime_ns
    response = _post(base, "/api/space/spaces/alpha/runtime/invoke", {
        "spaceId": "alpha",
        "methodName": "ping",
        "inputParameters": {},
        "currentSnapshotId": started["snapshot_id"],
    })
    after = (alpha / "data.json").stat().st_mtime_ns
    assert response["isSuccess"] is True
    assert response["isPersisted"] is False
    assert "spaceDataObject" not in response
    assert before == after


def test_whole_data_assignment_persists_and_removes_dropped_roots(host, spaces_root: Path):
    base, _ = host
    alpha = spaces_root / "alpha"
    (alpha / "data.json").write_text(json.dumps({
        "version": 1,
        "data": {"a": 1, "b": {"kept": True}},
    }), encoding="utf-8")
    (alpha / "main.mcs").write_text(
        "def reset:\n    @flow:\n        self.data = {\"a\": 10}\n        return {\"ok\": True}\n",
        encoding="utf-8",
    )
    started = _get(base, "/api/space/spaces/alpha/runtime/start")
    response = _post(base, "/api/space/spaces/alpha/runtime/invoke", {
        "spaceId": "alpha",
        "methodName": "reset",
        "inputParameters": {},
        "currentSnapshotId": started["snapshot_id"],
    })
    assert response["isSuccess"] is True
    assert response["isPersisted"] is True
    assert response["dataPatch"] == {"a": 10}
    assert response["dataRemovedRoots"] == ["b"]

    persisted = json.loads((alpha / "data.json").read_text(encoding="utf-8"))
    assert persisted["version"] == 2
    assert persisted["data"] == {"a": 10}

    # A fresh read of the Space sees the persisted document, not the in-memory
    # value of the invoke that wrote it.
    restarted = _get(base, "/api/space/spaces/alpha/runtime/start")
    assert restarted["data_keys"] == ["a"]


def test_mutate_then_assign_persists_the_inplace_change(host, spaces_root: Path):
    base, _ = host
    alpha = spaces_root / "alpha"
    (alpha / "data.json").write_text(json.dumps({
        "version": 1,
        "data": {"reports": {"count": 1}},
    }), encoding="utf-8")
    (alpha / "main.mcs").write_text(
        "def bump:\n"
        "    @flow:\n"
        "        data = self.data\n"
        "        data[\"reports\"][\"count\"] = 7\n"
        "        self.data = data\n"
        "        return {\"count\": data[\"reports\"][\"count\"]}\n",
        encoding="utf-8",
    )
    started = _get(base, "/api/space/spaces/alpha/runtime/start")
    response = _post(base, "/api/space/spaces/alpha/runtime/invoke", {
        "spaceId": "alpha",
        "methodName": "bump",
        "inputParameters": {},
        "currentSnapshotId": started["snapshot_id"],
    })
    assert response["isSuccess"] is True
    assert response["isPersisted"] is True
    assert response["dataPatch"] == {"reports": {"count": 7}}
    persisted = json.loads((alpha / "data.json").read_text(encoding="utf-8"))
    assert persisted["data"] == {"reports": {"count": 7}}


def test_inspect_data_is_schema_only_until_queried(host, spaces_root: Path):
    base, _ = host
    alpha = spaces_root / "alpha"
    (alpha / "main.mcs").write_text(
        "def seed:\n"
        "    @flow:\n"
        "        db.insert(\"items\", {\"id\": \"i1\", \"name\": \"one\"})\n"
        "        return db.count(\"items\", {})\n"
        "def list_items:\n"
        "    @flow:\n"
        "        return list(db.query(\"items\", fields=[\"id\", \"name\"], limit=10))\n",
        encoding="utf-8",
    )
    started = _get(base, "/api/space/spaces/alpha/runtime/start")
    assert started["snapshot_id"]
    seeded = _post(base, "/api/internal/mcl/invoke", {
        "workspaceId": "alpha",
        "type": "CALL_MCS",
        "methodOrEvent": "seed",
        "args": {},
    })
    assert seeded["ok"] is True
    assert seeded["returnData"] == 1

    schema = _post(base, "/api/internal/mcl/inspect", {
        "workspaceId": "alpha",
        "targets": ["data"],
    })
    assert schema["ok"] is True
    data = schema["returnData"]["data"]
    assert data["values"] is None
    assert data["schema"]["collections"]["items"]["count"] == 1
    assert "name" in data["schema"]["collections"]["items"]["fields"]
    assert "one" not in json.dumps(data["schema"])

    query = _post(base, "/api/internal/mcl/inspect", {
        "workspaceId": "alpha",
        "targets": ["data"],
        "dataOptions": {
            "query": {
                "collection": "items",
                "fields": ["id", "name"],
                "limit": 5,
            },
        },
    })
    values = query["returnData"]["data"]["values"]
    assert values["rows"] == [{"id": "i1", "name": "one"}]
    assert values["total"] == 1

    invoked = _post(base, "/api/internal/mcl/invoke", {
        "workspaceId": "alpha",
        "type": "CALL_MCS",
        "methodOrEvent": "list_items",
        "args": {},
    })
    assert invoked["ok"] is True
    assert invoked["returnData"] == [{"id": "i1", "name": "one"}]


def test_inspect_mcs_signatures_and_page_source(host, spaces_root: Path):
    base, _ = host
    alpha = spaces_root / "alpha"
    (alpha / "main.mcs").write_text(
        "def echo:\n"
        "    @input:\n"
        "        value(String): \"value\"\n"
        "    @return:\n"
        "        payload(Dict): \"payload\"\n"
        "    @flow:\n"
        "        return {\"value\": value}\n",
        encoding="utf-8",
    )
    payload = _post(base, "/api/internal/mcl/inspect", {
        "workspaceId": "alpha",
        "targets": ["mcs", "mcl"],
        "mode": "DEVELOPMENT",
        "pageOptions": {"page": "/"},
    })
    assert payload["ok"] is True
    result = payload["returnData"]
    assert result["mcs"]["source_code"].startswith("def echo:")
    assert any(method["name"] == "echo" for method in result["mcs"]["methods"])
    assert result["mcl"]["entry"] == "/"
    assert result["mcl"]["source_code"] is not None
    assert result["mcl"]["page"]["route"] == "/"


def test_invoke_returns_method_data_and_route(host, spaces_root: Path):
    base, _ = host
    alpha = spaces_root / "alpha"
    (alpha / "main.mcs").write_text(
        "def route_info:\n"
        "    @flow:\n"
        "        return {\"path\": self.route.path, \"id\": self.route.query.get(\"id\")}\n",
        encoding="utf-8",
    )
    _get(base, "/api/space/spaces/alpha/runtime/start")
    response = _post(base, "/api/internal/mcl/invoke", {
        "workspaceId": "alpha",
        "type": "CALL_MCS",
        "methodOrEvent": "route_info",
        "args": {},
        "route": "/sub_pages/kb",
        "pageQuery": {"id": "n1"},
    })
    assert response["ok"] is True
    assert response["returnData"] == {"path": "/sub_pages/kb", "id": "n1"}
    assert "statePatch" in response


def test_inspect_data_path_navigates_schema_without_values(host, spaces_root: Path):
    base, _ = host
    alpha = spaces_root / "alpha"
    (alpha / "data.json").write_text(json.dumps({
        "version": 1,
        "data": {
            "cfg": {"theme": "dark", "flags": [True, False]},
            "rows": [{"id": "r1", "name": "secret-one"}],
        },
    }), encoding="utf-8")
    payload = _post(base, "/api/internal/mcl/inspect", {
        "workspaceId": "alpha",
        "targets": ["data"],
        "dataOptions": {"path": "cfg"},
    })
    assert payload["ok"] is True
    node = payload["returnData"]["data"]["node"]
    assert node["path"] == "cfg"
    assert node["schema"]["fields"]["theme"]["type"] == "string"
    assert "dark" not in json.dumps(payload["returnData"]["data"])

    rows = _post(base, "/api/internal/mcl/inspect", {
        "workspaceId": "alpha",
        "targets": ["data"],
        "dataOptions": {"path": "rows.0"},
    })
    assert rows["returnData"]["data"]["node"]["schema"]["fields"]["id"]["type"] == "string"
    assert "secret-one" not in json.dumps(rows["returnData"]["data"])


def test_capabilities_endpoint_exposes_redacted_policy(host):
    base, _ = host
    payload = _get(base, "/api/internal/mcl/capabilities")
    assert payload["ok"] is True
    assert payload["engine"] in {"tree", "compiled"}
    assert payload["config"]["urls"]["enabled"] is True
    assert isinstance(payload["config"]["http"]["enabled"], bool)
    # No values are echoed, only key names/policy.
    assert "env" in payload["config"]
    assert "keys" in payload["config"]["env"]
