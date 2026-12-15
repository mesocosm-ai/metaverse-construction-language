"""Agent-session polling: trigger returns at once, the page reads the state back."""

from __future__ import annotations

import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from mcl_sdk.domain.contract.skill import (
    AgentSessionInvocationPayload,
    agent_session_state_result,
    parse_agent_session_state_call,
)
from mcl_sdk.server.http import ReferenceHost

TOKEN = "test-gateway-token"


class _Gateway(BaseHTTPRequestHandler):
    """Minimal stand-in for an agent gateway (POST trigger + GET state)."""

    calls: list[tuple[str, str]] = []
    session_id = "session-triggered"
    answer = "the whole answer"

    def log_message(self, *args):  # noqa: D102 - silence test output
        pass

    def _authorized(self) -> bool:
        return self.headers.get("authorization") == "Bearer " + TOKEN

    def _send(self, status: int, payload: dict) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:  # noqa: N802 - stdlib
        type(self).calls.append(("POST", self.path))
        if not self._authorized():
            self._send(401, {"success": False})
            return
        length = int(self.headers.get("content-length") or 0)
        body = json.loads(self.rfile.read(length) or b"{}")
        self._send(200, {
            "success": True,
            "mode": body.get("mode", "return_content"),
            "session_id": type(self).session_id,
            "model_id": "deepseek/test",
            "is_new_session": True,
            "assistant_message": "",
            "running": True,
            "error_code": "",
            "error_message": "",
        })

    def do_GET(self) -> None:  # noqa: N802 - stdlib
        type(self).calls.append(("GET", self.path))
        if not self._authorized():
            self._send(401, {"success": False})
            return
        self._send(200, {
            "success": True,
            "session_id": type(self).session_id,
            "status": "idle",
            "assistant_message": type(self).answer,
            "error_code": "",
            "error_message": "",
        })


@pytest.fixture()
def gateway(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    _Gateway.calls = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Gateway)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    state_dir = tmp_path / "gateway-state"
    state_dir.mkdir()
    (state_dir / "agent-gateway.json").write_text(json.dumps({
        "version": 1,
        "url": f"http://127.0.0.1:{server.server_port}",
        "token": TOKEN,
        "pid": os.getpid(),
    }), encoding="utf-8")
    monkeypatch.setenv("MCL_AGENT_GATEWAY_DIR", str(state_dir))
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def _host(tmp_path: Path) -> ReferenceHost:
    space = tmp_path / "alpha"
    space.mkdir(exist_ok=True)
    (space / "SPACE.md").write_text("---\nname: Alpha\n---\n", encoding="utf-8")
    (space / "main.mcl").write_text("<view>\n</view>\n", encoding="utf-8")
    return ReferenceHost(str(tmp_path))


def test_trigger_marks_the_turn_detached_instead_of_waiting(tmp_path: Path, gateway) -> None:
    host = _host(tmp_path)
    result = host._agent_session_executor(
        AgentSessionInvocationPayload(user_prompt="hi", mode="return_content"),
        {"space_id": "alpha"},
    )
    assert result["success"] is True
    assert result["session_id"] == "session-triggered"
    assert result["assistant_message"] == ""
    # The executor pops this before the page sees it; it is what tells the
    # Space "已发起，去轮询" instead of "空回复".
    assert result["_agent_session_detached"] is True
    assert ("POST", "/agent-session") in _Gateway.calls


def test_agent_session_state_reads_the_answer_back(tmp_path: Path, gateway) -> None:
    host = _host(tmp_path)
    state = host.agent_session_state("session-triggered")
    assert state["success"] is True
    assert state["status"] == "idle"
    assert state["assistant_message"] == "the whole answer"
    assert _Gateway.calls[-1][0] == "GET"


def test_agent_session_state_reports_a_missing_gateway(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MCL_AGENT_GATEWAY_DIR", str(tmp_path / "absent"))
    host = _host(tmp_path)
    state = host.agent_session_state("session-1")
    assert state["success"] is False
    assert state["error_code"] == "agent_unavailable"


def test_state_call_parsing_and_result_shape() -> None:
    session_id, error = parse_agent_session_state_call({"session_id": " session-1 "})
    assert error is None
    assert session_id == "session-1"

    _, error = parse_agent_session_state_call({"session_id": "   "})
    assert error is not None and error["error_code"] == "invalid_session_id"

    _, error = parse_agent_session_state_call({"session_id": "s", "mode": "x"})
    assert error is not None and "does not support" in error["error_message"]

    failed = agent_session_state_result(success=False, session_id="s", error_code="x", error_message="boom")
    assert failed["status"] == "unknown"
    assert failed["assistant_message"] == ""

    ok = agent_session_state_result(success=True, session_id="s", status="idle", assistant_message="hi")
    assert ok["status"] == "idle"
    assert ok["assistant_message"] == "hi"
