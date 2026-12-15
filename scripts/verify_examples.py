#!/usr/bin/env python3
"""Verify every Space under ``examples/`` without network access.

The script copies the examples into a temporary directory, starts an in-process
reference host on a free loopback port, drives each Space through the public
HTTP endpoints, and asserts the documented outcomes. It uses only the Python
standard library plus this repository's ``sdk/src`` package.

    python scripts/verify_examples.py
"""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
import threading
import urllib.request
from contextlib import contextmanager
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Iterator, Tuple

ROOT = Path(__file__).resolve().parents[1]
SDK_SRC = ROOT / "sdk" / "src"
if str(SDK_SRC) not in sys.path:
    sys.path.insert(0, str(SDK_SRC))

from mcl_sdk.application.compiler.orchestrator import CompileOrchestrator, CompileRequest
from mcl_sdk.domain.contract.schema import LanguageType
from mcl_sdk.infrastructure.capabilities import CapabilityRuntime
from mcl_sdk.server.http import ReferenceHost, make_handler

EXPECTED_SPACES = {"hello", "board", "components", "schedule", "capabilities"}


def _request(base: str, path: str, body: Dict[str, Any] | None = None) -> Dict[str, Any]:
    data = None
    headers = {}
    method = "GET"
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["content-type"] = "application/json"
        method = "POST"
    request = urllib.request.Request(base + path, data=data, headers=headers, method=method)
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


def _get(base: str, path: str) -> Dict[str, Any]:
    return _request(base, path)


def _post(base: str, path: str, body: Dict[str, Any]) -> Dict[str, Any]:
    return _request(base, path, body)


def _invoke(base: str, space: str, body: Dict[str, Any]) -> Dict[str, Any]:
    payload = {"workspaceId": space, **body}
    result = _post(base, "/api/internal/mcl/invoke", payload)
    assert result.get("ok") is True, (space, body, result)
    return result


def _errors(started: Dict[str, Any], label: str) -> None:
    errors = [
        item
        for item in (started.get("diagnostics") or [])
        if str(item.get("severity") or "").lower() in {"error", "fatal"}
    ]
    assert not errors, (label, errors)
    assert started.get("error") == "", (label, started.get("error"))


@contextmanager
def _host(spaces_root: Path, *, files_root: Path | None = None) -> Iterator[Tuple[str, ReferenceHost]]:
    env = {"MCL_CAP_BASE_DIR": str(spaces_root)}
    if files_root is not None:
        env["MCL_CAP_FILES_ROOTS"] = str(files_root)
    capabilities = CapabilityRuntime.from_env(env, spaces_root=str(spaces_root))
    backend = ReferenceHost(str(spaces_root), capabilities=capabilities)
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(backend))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", backend
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def _check_start_payload(base: str, space: str) -> Dict[str, Any]:
    started = _get(base, f"/api/space/spaces/{space}/runtime/start")
    assert started.get("contract_version") == "2.2.0", (space, started.get("contract_version"))
    assert started.get("runtime", {}).get("mode") == "strict", (space, started.get("runtime"))
    _errors(started, f"start {space}")
    return started


def _verify_hello(base: str) -> None:
    _check_start_payload(base, "hello")
    response = _invoke(
        base,
        "hello",
        {"type": "TRIGGER_ACTION", "elementId": "hello_btn", "event": "click", "route": "/"},
    )
    assert response.get("statePatch", {}).get("message") == "Hello, MCL from MCS", response


def _verify_board(base: str) -> None:
    _check_start_payload(base, "board")
    pages = _get(base, "/api/space/spaces/board/pages")
    routes = {item.get("route") for item in pages.get("pages") or []}
    assert {"/", "/sub_pages/stats"} <= routes, routes

    added = _invoke(
        base,
        "board",
        {"type": "CALL_MCS", "methodName": "add_task", "inputParameters": {"title": "Alpha"}},
    )
    rows = added.get("returnData", {}).get("rows") or []
    assert len(rows) == 1 and rows[0].get("status") == "backlog", rows
    task_id = rows[0]["id"]

    for expected in ("doing", "done"):
        advanced = _invoke(
            base,
            "board",
            {
                "type": "CALL_MCS",
                "methodName": "advance_task",
                "inputParameters": {"task_id": task_id},
            },
        )
        rows = advanced.get("returnData", {}).get("rows") or []
        assert rows and rows[0].get("status") == expected, rows

    stats = _invoke(
        base,
        "board",
        {"type": "CALL_MCS", "methodName": "task_stats", "inputParameters": {}},
    )
    assert stats.get("returnData", {}).get("done") == 1, stats.get("returnData")

    page = _invoke(
        base,
        "board",
        {"type": "CALL_MCL_SCRIPT", "methodName": "init", "route": "/sub_pages/stats"},
    )
    assert page.get("statePatch", {}).get("done") == 1, page.get("statePatch")


def _verify_components(base: str) -> None:
    started = _check_start_payload(base, "components")
    assert started.get("ir_tree"), "component page has no IR"
    opened = _invoke(
        base,
        "components",
        {"type": "CALL_MCL_SCRIPT", "methodName": "open_dialog", "route": "/"},
    )
    assert opened.get("statePatch", {}).get("dialog_open") is True, opened.get("statePatch")
    closed = _invoke(
        base,
        "components",
        {"type": "CALL_MCL_SCRIPT", "methodName": "close_dialog", "route": "/"},
    )
    assert closed.get("statePatch", {}).get("dialog_open") is False, closed.get("statePatch")


def _verify_schedule(base: str, spaces_root: Path) -> None:
    _check_start_payload(base, "schedule")
    source = (spaces_root / "schedule" / "main.mcs").read_text(encoding="utf-8")
    snapshot = CompileOrchestrator().compile(
        CompileRequest(
            source_code=source,
            language_type=LanguageType.MCS,
            contract_version="2.2.0",
            profile_name="strict",
            target="default",
            runtime_mode="strict",
        )
    )
    manifests = snapshot.executable_artifacts.get("schedule_manifests") or []
    assert any(getattr(item, "task_id", "") == "hourly_refresh" for item in manifests), manifests

    refreshed = _invoke(
        base,
        "schedule",
        {"type": "CALL_MCS", "methodName": "refresh_events", "inputParameters": {}},
    )
    assert refreshed.get("returnData", {}).get("refreshed") is True, refreshed.get("returnData")


def _verify_capabilities(base: str) -> None:
    _check_start_payload(base, "capabilities")
    denied = _invoke(
        base,
        "capabilities",
        {"type": "CALL_MCS", "methodName": "read_note", "inputParameters": {}},
    )
    returned = denied.get("returnData") or {}
    assert returned.get("ok") is False and returned.get("code") == "CAPABILITY_UNAVAILABLE", returned


def _verify_allowed_capabilities(spaces_root: Path) -> None:
    with _host(spaces_root, files_root=spaces_root) as (base, _):
        allowed = _invoke(
            base,
            "capabilities",
            {"type": "CALL_MCS", "methodName": "read_note", "inputParameters": {}},
        )
        returned = allowed.get("returnData") or {}
        assert returned.get("ok") is True, returned
        assert "deny-by-default" in str(returned.get("text") or ""), returned


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="mcl-examples-") as workspace:
        root = Path(workspace) / "examples"
        shutil.copytree(ROOT / "examples", root)

        with _host(root) as (base, _):
            spaces = {item["path"] for item in _get(base, "/api/space/spaces").get("spaces") or []}
            assert EXPECTED_SPACES <= spaces, sorted(spaces)
            _verify_hello(base)
            _verify_board(base)
            _verify_components(base)
            _verify_schedule(base, root)
            _verify_capabilities(base)

        _verify_allowed_capabilities(root)

    print("OK: verified 5 examples (hello, board, components, schedule, capabilities)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
