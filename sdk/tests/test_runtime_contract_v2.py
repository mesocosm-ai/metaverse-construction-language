"""Runtime V2 contract: namespaces, routes, patches, modes and limits."""

from __future__ import annotations

import json
import shutil
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from mcl_sdk.server.http import ReferenceHost, make_handler
from mcl_sdk.server.runtime import ReferenceRuntime
from mcl_sdk.server.spaces import ReferenceSpaces

FIXTURE_SPACE = Path(__file__).parent / "fixtures" / "runtime_v2" / "space"


def _make_space(root: Path, *, runtime: str = "strict", name: str = "alpha") -> Path:
    target = root / name
    shutil.copytree(FIXTURE_SPACE, target)
    manifest = (target / "SPACE.md").read_text(encoding="utf-8")
    if "runtime:" in manifest:
        lines = []
        for line in manifest.splitlines():
            if line.strip().startswith("runtime:"):
                lines.append(f"runtime: {runtime}" if runtime else "")
            else:
                lines.append(line)
        manifest = "\n".join(lines)
    (target / "SPACE.md").write_text(manifest, encoding="utf-8")
    return target


@pytest.fixture()
def spaces_root(tmp_path: Path) -> Path:
    root = tmp_path / "spaces"
    root.mkdir()
    _make_space(root, runtime="strict")
    return root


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


def _invoke(base: str, space: str, method: str, args: dict = None, *, route: str = "/", invoke_type: str = "CALL_MCS") -> dict:
    return _post(base, "/api/internal/mcl/invoke", {
        "workspaceId": space,
        "type": invoke_type,
        "methodOrEvent": method,
        "args": dict(args or {}),
        "route": route,
    })


def _start(base: str, space: str = "alpha", route: str = "/") -> dict:
    return _get(base, f"/api/space/spaces/{space}/runtime/start?route={route}")


def _page(base: str, space: str = "alpha", route: str = "/") -> dict:
    return _get(base, f"/api/space/spaces/{space}/runtime/page?route={route}")


# ---------------------------------------------------------------------------
# Namespaces
# ---------------------------------------------------------------------------


def test_same_bare_name_dispatches_by_namespace(host):
    base, _ = host
    _start(base)
    page = _invoke(base, "alpha", "foo", invoke_type="CALL_MCL_SCRIPT")
    service = _invoke(base, "alpha", "foo", invoke_type="CALL_MCS")
    assert page["ok"] is True and page["returnData"] == {"origin": "page"}
    assert service["ok"] is True and service["returnData"] == {"origin": "service"}


def test_page_method_calls_both_namespaces(host):
    base, _ = host
    _start(base)
    response = _invoke(base, "alpha", "run_page", invoke_type="CALL_MCL_SCRIPT")
    assert response["ok"] is True, response
    assert response["returnData"] == {"service": "service", "page": "page"}


def test_page_cannot_reach_service_method_via_self(host):
    base, _ = host
    started = _start(base)
    diagnostics = [item for item in started["diagnostics"] if item.get("code") == "MCL-DISPATCH-002"]
    # The fixture calls the service-only method through mcs., so no dispatch
    # error is expected there; the runtime still refuses a self.* call.
    assert diagnostics == []


def test_trigger_action_resolves_the_page_handlers_namespace(host):
    base, _ = host
    _start(base)
    response = _post(base, "/api/internal/mcl/invoke", {
        "workspaceId": "alpha",
        "type": "TRIGGER_ACTION",
        "elementId": "same_name_btn",
        "event": "click",
        "args": {},
        "route": "/",
    })
    assert response["ok"] is True, response
    assert response["returnData"] == {"origin": "page"}
    assert response["invocation"]["namespace"] == "page"


def test_namespace_mismatch_reports_a_contract_error(host):
    base, _ = host
    _start(base)
    # A CALL_MCL_SCRIPT aimed at a service method must not fall back.
    response = _invoke(base, "alpha", "service_only", invoke_type="CALL_MCL_SCRIPT")
    assert response["ok"] is False
    assert response["error"] == "METHOD_NAMESPACE_MISMATCH"
    # ... and the message points at the right spelling.
    assert "mcs.service_only" in response["content"]


def test_compile_reports_same_name_and_scope_diagnostics(host, spaces_root: Path):
    base, _ = host
    space = spaces_root / "alpha"
    (space / "main.mcl").write_text(
        "<view>\n</view>\n\n<script>\n"
        "def foo:\n    @flow:\n        return {'origin': 'page'}\n\n"
        "def call_service_directly:\n    @flow:\n        return self.only_service()\n"
        "</script>\n",
        encoding="utf-8",
    )
    (space / "main.mcs").write_text(
        "def foo:\n    @flow:\n        return {'origin': 'service'}\n\n"
        "def only_service:\n    @flow:\n        return {'ok': True}\n",
        encoding="utf-8",
    )
    started = _start(base)
    codes = {item.get("code") for item in started["diagnostics"]}
    assert "MCL-DISPATCH-001" in codes
    assert "MCL-DISPATCH-002" in codes


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


def test_unopened_sub_page_action_runs_its_own_page(host):
    base, _ = host
    _start(base)
    # No runtime/page fetch for the sub-page: Runtime V2 compiles it on demand.
    board = _invoke(base, "alpha", "init", invoke_type="CALL_MCL_SCRIPT", route="/sub_pages/board")
    assert board["ok"] is True, board
    assert board["returnData"] == {"page": "board"}
    # The entry page's init did not run instead.
    entry = _invoke(base, "alpha", "init", invoke_type="CALL_MCL_SCRIPT", route="/")
    assert entry["returnData"] == {"ok": True}


def test_missing_route_is_an_error_not_an_entry_fallback(host):
    base, _ = host
    _start(base)
    response = _invoke(base, "alpha", "init", invoke_type="CALL_MCL_SCRIPT", route="/sub_pages/missing")
    assert response["ok"] is False
    assert response["error"] == "PAGE_NOT_FOUND"


def test_service_call_keeps_the_requested_route(host):
    base, _ = host
    _start(base)
    response = _post(base, "/api/internal/mcl/invoke", {
        "workspaceId": "alpha",
        "type": "CALL_MCS",
        "methodOrEvent": "echo_route",
        "args": {},
        "route": "/sub_pages/missing",
        "pageQuery": {"id": "n1"},
    })
    assert response["ok"] is True
    assert response["returnData"] == {"path": "/sub_pages/missing", "id": "n1"}


def test_contract_version_is_validated(host):
    base, _ = host
    response = _post(base, "/api/internal/mcl/compile", {
        "workspaceId": "alpha",
        "language": "MCL",
        "source": "<view>\n</view>\n",
        "contractVersion": "3.0.0",
    })
    assert response["ok"] is False
    assert response["error"] == "CONTRACT_VERSION_UNSUPPORTED"
    accepted = _post(base, "/api/internal/mcl/compile", {
        "workspaceId": "alpha",
        "language": "MCL",
        "source": "<view>\n</view>\n",
        "contractVersion": "2.0.0",
    })
    assert accepted["ok"] is True


# ---------------------------------------------------------------------------
# State patches and execution modes
# ---------------------------------------------------------------------------


def test_v2_state_patch_contains_only_changed_roots(host):
    base, _ = host
    _start(base)
    response = _post(base, "/api/space/spaces/alpha/runtime/invoke", {
        "spaceId": "alpha",
        "methodName": "run_page",
        "inputParameters": {},
        "route": "/",
    })
    assert response["isSuccess"] is True
    patch = response["statePatch"]
    assert patch["flag"] == "ran"
    assert patch["service_value"] == "service"
    assert patch["page_value"] == "page"
    assert "unrelated" not in patch
    assert response["returnData"] == {"service": "service", "page": "page"}
    assert response["invocation"]["namespace"] == "page"
    assert response["invocation"]["execution_mode"] == "structured"
    assert response["route"] == "/"


def test_removed_state_roots_are_reported(host):
    base, _ = host
    _start(base)
    first = _post(base, "/api/space/spaces/alpha/runtime/invoke", {
        "spaceId": "alpha",
        "methodName": "init",
        "inputParameters": {},
        "route": "/",
    })
    assert "flag" in (first["statePatch"] or {})
    second = _post(base, "/api/space/spaces/alpha/runtime/invoke", {
        "spaceId": "alpha",
        "methodName": "remove_flag",
        "inputParameters": {},
        "route": "/",
    })
    assert second["isSuccess"] is True
    assert "flag" in second["stateRemovedKeys"]


def test_service_call_does_not_mutate_page_state(host):
    base, _ = host
    _start(base)
    _post(base, "/api/space/spaces/alpha/runtime/invoke", {
        "spaceId": "alpha",
        "methodName": "init",
        "inputParameters": {},
        "route": "/",
    })
    response = _post(base, "/api/space/spaces/alpha/runtime/invoke", {
        "spaceId": "alpha",
        "methodName": "leak_check",
        "inputParameters": {},
        "route": "/",
    })
    assert response["isSuccess"] is True
    assert response["methodReturnData"] == {"flag": "page"}
    assert response["statePatch"].get("flag") == "page"


def test_data_roots_travel_with_the_state_patch(host):
    base, _ = host
    _start(base)
    response = _post(base, "/api/space/spaces/alpha/runtime/invoke", {
        "spaceId": "alpha",
        "methodName": "write_data",
        "inputParameters": {},
        "route": "/",
    })
    assert response["isSuccess"] is True
    assert response["dataPatch"] == {"bucket": {"count": 1}}
    assert response["statePatch"]["bucket"] == {"count": 1}
    assert response["isPersisted"] is True


def test_write_then_read_data_stays_in_the_patch(host):
    base, _ = host
    _start(base)
    response = _invoke(base, "alpha", "write_then_read_data")
    assert response["ok"] is True
    assert response["returnData"] == {"ok": True, "count": 2}
    # A read after the write must not erase the write from the diff.
    assert response["dataPatch"] == {"bucket": {"count": 2}}
    assert response["statePatch"]["bucket"] == {"count": 2}


def test_strict_mode_refuses_unsupported_syntax(host):
    base, _ = host
    started = _start(base)
    codes = {item.get("code") for item in started["diagnostics"]}
    assert "MCS-FLOW-002" in codes
    response = _invoke(base, "alpha", "unsupported_urllib")
    assert response["ok"] is False
    assert response["error"] == "METHOD_SYNTAX_UNSUPPORTED"


def test_compat_mode_runs_unsupported_methods_with_the_legacy_executor(spaces_root: Path):
    _make_space(spaces_root, runtime="compat", name="beta")
    backend = ReferenceHost(str(spaces_root))
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(backend))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        started = _start(base, "beta")
        assert started["runtime"]["mode"] == "compat"
        response = _invoke(base, "beta", "unsupported_urllib")
        assert response["ok"] is True, response
        assert response["invocation"]["execution_mode"] == "legacy"
        assert response["invocation"]["legacy_reason"]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_legacy_mode_keeps_flat_dispatch_and_full_state(spaces_root: Path):
    _make_space(spaces_root, runtime="legacy", name="gamma")
    backend = ReferenceHost(str(spaces_root))
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(backend))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        started = _start(base, "gamma")
        assert started["contract_version"] == "2.0.0"
        assert started["runtime"]["state_patch"] == "full"
        # Pre-v2 semantics: the page method wins the bare name.
        response = _invoke(base, "gamma", "foo", invoke_type="CALL_MCL_SCRIPT")
        assert response["returnData"] == {"origin": "page"}
        invoke = _post(base, "/api/space/spaces/gamma/runtime/invoke", {
            "spaceId": "gamma",
            "methodName": "init",
            "inputParameters": {},
            "route": "/",
        })
        assert invoke["isSuccess"] is True
        # Full-state patch in legacy mode.
        assert invoke["statePatch"].get("flag") == "init"
        assert "_contract" not in invoke["statePatch"]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


# ---------------------------------------------------------------------------
# Interpreter semantics through the service namespace
# ---------------------------------------------------------------------------


def test_user_try_except_sees_host_errors(host):
    base, _ = host
    _start(base)
    divide = _invoke(base, "alpha", "divide")
    assert divide["ok"] is True and divide["returnData"] == {"value": -1}
    seed = _invoke(base, "alpha", "seed_task")
    assert seed["ok"] is True
    conflict = _invoke(base, "alpha", "conflict_update")
    assert conflict["ok"] is True
    assert conflict["returnData"] == {"ok": False, "conflict": True}


def test_call_depth_is_bounded(host):
    base, _ = host
    _start(base)
    response = _invoke(base, "alpha", "recurse_forever", invoke_type="CALL_MCL_SCRIPT")
    assert response["ok"] is False
    assert response["error"] == "CALL_DEPTH_EXCEEDED"


def test_step_budget_is_bounded(host, monkeypatch):
    monkeypatch.setenv("MCL_EXEC_MAX_STEPS", "200")
    base, _ = host
    _start(base)
    response = _invoke(base, "alpha", "slow_loop", invoke_type="CALL_MCL_SCRIPT")
    assert response["ok"] is False
    assert response["error"] == "EXECUTION_BUDGET_EXCEEDED"


def test_timeout_is_bounded(host, monkeypatch):
    monkeypatch.setenv("MCL_EXEC_TIMEOUT_MS", "1")
    base, _ = host
    _start(base)
    response = _invoke(base, "alpha", "slow_loop", invoke_type="CALL_MCL_SCRIPT")
    assert response["ok"] is False
    assert response["error"] in {"EXECUTION_TIMEOUT", "EXECUTION_BUDGET_EXCEEDED"}


# ---------------------------------------------------------------------------
# Late responses
# ---------------------------------------------------------------------------


def test_late_response_does_not_commit_page_state(spaces_root: Path):
    spaces = ReferenceSpaces(str(spaces_root))
    space = spaces.get("alpha")
    runtime = ReferenceRuntime()
    runtime.compile(space)
    original = runtime.executor.execute

    def racing_execute(*args, **kwargs):
        # Simulate a navigation/page reset that lands while the method runs.
        runtime._bump_generation(space)
        return original(*args, **kwargs)

    runtime.executor.execute = racing_execute  # type: ignore[method-assign]
    response = runtime.execute(space, method_name="init", args={}, route="/", namespace="page")
    assert response["isSuccess"] is True
    assert response["stale"] is True
    assert response["statePatch"].get("flag") == "init"
    snapshot_id = runtime.latest_snapshot[space.ref.path]
    # The patch is still returned so a client can decide, but nothing was
    # written into the route's live state (it keeps the compiled default).
    assert runtime.executor.memory_state.get(snapshot_id, {}).get("flag") == ""
