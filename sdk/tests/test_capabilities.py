"""Host capability ports: policy, limits, failure codes and audit."""

from __future__ import annotations

import io
import json
import threading
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from mcl_sdk.application.runtime.interpreter import ExecutionBudget, ExecutionControlError
from mcl_sdk.infrastructure.capabilities import (
    CAPABILITY_ADAPTER_MISSING,
    CAPABILITY_CANCELLED,
    CAPABILITY_DENIED,
    CAPABILITY_LIMIT_EXCEEDED,
    CAPABILITY_TIMEOUT,
    CAPABILITY_UNAVAILABLE,
    CapabilityConfig,
    CapabilityError,
    CapabilityRuntime,
)


def _runtime(**env) -> CapabilityRuntime:
    return CapabilityRuntime(CapabilityConfig.from_env({str(key): str(value) for key, value in env.items()}))


def _invocation(runtime: CapabilityRuntime, budget=None, context=None):
    return runtime.invocation(budget or ExecutionBudget(), context or {"space_id": "s", "method_name": "m"})


def _minimal_xlsx() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(
            "xl/sharedStrings.xml",
            '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            "<si><t>Name</t></si><si><t>Qty</t></si><si><t>apple</t></si>"
            "</sst>",
        )
        archive.writestr(
            "xl/workbook.xml",
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            '<sheets><sheet name="Sheet1" sheetId="1" r:id="rId1"/></sheets></workbook>',
        )
        archive.writestr(
            "xl/_rels/workbook.xml.rels",
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Target="worksheets/sheet1.xml" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet"/>'
            "</Relationships>",
        )
        archive.writestr(
            "xl/worksheets/sheet1.xml",
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
            '<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c></row>'
            '<row r="2"><c r="A2" t="s"><v>2</v></c><c r="B2"><v>3</v></c></row>'
            "</sheetData></worksheet>",
        )
    return buffer.getvalue()


class _JsonHandler(BaseHTTPRequestHandler):
    body = json.dumps({"ok": True, "hits": [{"title": "x"}]}).encode()
    delay = 0.0
    size = 0
    last_user_agent = None

    def do_GET(self):  # noqa: N802 - stdlib
        type(self).last_user_agent = self.headers.get("User-Agent")
        if self.delay:
            time.sleep(self.delay)
        payload = (b"x" * self.size) if self.size else self.body
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *args):
        return


@pytest.fixture()
def local_http():
    handler = type("Handler", (_JsonHandler,), {})
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", handler
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_urls_is_pure_and_always_enabled():
    runtime = _runtime()
    urls = _invocation(runtime).bindings["urls"]
    assert urls.quote("a b/c", safe="") == "a%20b%2Fc"
    assert urls.urlencode({"a": 1}) == "a=1"
    assert urls.parse_qs("a=1&a=2") == {"a": ["1", "2"]}


def test_files_disabled_returns_unavailable(tmp_path: Path):
    runtime = _runtime()
    files = _invocation(runtime).bindings["files"]
    result = files.read_text(str(tmp_path / "x.txt"))
    assert not result.ok
    assert result.error.code == CAPABILITY_UNAVAILABLE
    result = files.exists(str(tmp_path / "x.txt"))
    assert not result.ok
    assert result.error.code == CAPABILITY_UNAVAILABLE


def test_files_read_path_guard_and_limit(tmp_path: Path):
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    secret = tmp_path / "secret.txt"
    secret.write_text("secret", encoding="utf-8")
    (allowed / "hello.txt").write_text("hello", encoding="utf-8")
    runtime = _runtime(MCL_CAP_FILES_ROOTS=str(allowed))
    files = _invocation(runtime).bindings["files"]

    assert files.read_text(str(allowed / "hello.txt")).value == "hello"
    assert files.exists(str(allowed / "hello.txt")).value is True
    assert files.stat(str(allowed / "hello.txt")).value["size"] == 5

    denied = files.read_text(str(secret))
    assert not denied.ok
    assert denied.error.code == CAPABILITY_DENIED

    traversal = files.read_text(str(allowed / ".." / "secret.txt"))
    assert not traversal.ok
    assert traversal.error.code == CAPABILITY_DENIED

    limited = _runtime(MCL_CAP_FILES_ROOTS=str(allowed), MCL_CAP_FILES_MAX_BYTES="2")
    small = _invocation(limited).bindings["files"].read_bytes(str(allowed / "hello.txt"))
    assert not small.ok
    assert small.error.code == CAPABILITY_LIMIT_EXCEEDED


def test_files_symlink_escape_is_denied(tmp_path: Path):
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("outside", encoding="utf-8")
    link = allowed / "link.txt"
    try:
        link.symlink_to(outside)
    except (OSError, NotImplementedError):  # pragma: no cover - platform
        pytest.skip("symlinks unavailable")
    runtime = _runtime(MCL_CAP_FILES_ROOTS=str(allowed))
    result = _invocation(runtime).bindings["files"].read_text(str(link))
    assert not result.ok
    assert result.error.code == CAPABILITY_DENIED


def test_env_allowlist(monkeypatch):
    monkeypatch.setenv("MCL_CAP_TEST_VALUE", "visible")
    runtime = _runtime(MCL_CAP_ENV_KEYS="MCL_CAP_TEST_VALUE")
    env = _invocation(runtime).bindings["env"]
    assert env.get("MCL_CAP_TEST_VALUE").value == "visible"
    assert env.keys().value == ["MCL_CAP_TEST_VALUE"]
    denied = env.get("PATH")
    assert not denied.ok
    assert denied.error.code == CAPABILITY_DENIED


def test_tasks_disabled_and_declarative_run(tmp_path: Path):
    runtime = _runtime()
    assert _invocation(runtime).bindings["tasks"].run("missing").error.code == CAPABILITY_UNAVAILABLE

    registry = tmp_path / "tasks.json"
    registry.write_text(
        json.dumps(
            {
                "tasks": {
                    "echo": {
                        "argv": ["/bin/echo", "{text}"],
                        "timeout_ms": 2000,
                        "max_output_bytes": 16,
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    runtime = _runtime(MCL_CAP_TASKS_FILE=str(registry))
    tasks = _invocation(runtime).bindings["tasks"]
    result = tasks.run("echo", args={"text": "hello"})
    assert result.ok, result.error
    assert result.value["returncode"] == 0
    assert "hello" in result.value["stdout"]
    missing = tasks.run("echo", args={})
    assert not missing.ok
    assert missing.error.code == "CAPABILITY_INVALID_REQUEST"


def test_documents_stdlib_parsers(tmp_path: Path, monkeypatch):
    xlsx = tmp_path / "demo.xlsx"
    xlsx.write_bytes(_minimal_xlsx())
    runtime = _runtime(MCL_CAP_FILES_ROOTS=str(tmp_path))
    documents = _invocation(runtime).bindings["documents"]
    sheets = documents.xlsx_sheets(str(xlsx))
    assert sheets.ok, sheets.error
    assert sheets.value[0]["columns"] == ["Name", "Qty"]
    assert sheets.value[0]["rows"] == [["apple", "3"]]

    csv_rows = documents.csv_rows("a,b\n1,2\n")
    assert csv_rows.value["columns"] == ["a", "b"]
    assert csv_rows.value["rows"] == [["1", "2"]]

    assert documents.html_to_text("<h1>Hi</h1><p>x &amp; y</p>").value.startswith("# Hi")

    missing = documents.docx_to_markdown(str(tmp_path / "x.docx"))
    assert not missing.ok
    assert missing.error.code == CAPABILITY_ADAPTER_MISSING


def test_documents_rejects_xml_doctype(tmp_path: Path):
    root = tmp_path / "xml"
    root.mkdir()
    runtime = _runtime(MCL_CAP_FILES_ROOTS=str(tmp_path))
    # ElementTree façade lives in facades.py; the high-level xlsx parser guards
    # sharedStrings with the same DOCTYPE/ENTITY check.
    payload = io.BytesIO()
    with zipfile.ZipFile(payload, "w") as archive:
        archive.writestr("xl/sharedStrings.xml", '<!DOCTYPE x [<!ENTITY y "z">]><sst/>')
        archive.writestr("xl/workbook.xml", "<workbook/>")
    (root / "bad.xlsx").write_bytes(payload.getvalue())
    result = _invocation(runtime).bindings["documents"].xlsx_sheets(str(root / "bad.xlsx"))
    assert not result.ok
    assert result.error.code in {"CAPABILITY_DENIED", "CAPABILITY_FAILURE"}


def test_http_allowlist_size_and_success(local_http):
    url, handler = local_http
    handler.size = 0
    handler.delay = 0.0
    runtime = _runtime(
        MCL_CAP_HTTP_HOSTS="127.0.0.1",
        MCL_CAP_HTTP_ALLOW_PRIVATE="1",
        MCL_CAP_HTTP_ALLOW_HTTP="1",
        MCL_CAP_HTTP_MAX_BYTES="100000",
    )
    http = _invocation(runtime).bindings["http"]
    assert http.get_json(url).value["ok"] is True
    assert "hits" in http.get_json(url).value

    denied = _runtime(MCL_CAP_HTTP_HOSTS="example.com").invocation().bindings["http"]
    denied_result = denied.get_text(url)
    assert not denied_result.ok
    assert denied_result.error.code == CAPABILITY_DENIED

    small = _runtime(
        MCL_CAP_HTTP_HOSTS="127.0.0.1",
        MCL_CAP_HTTP_ALLOW_PRIVATE="1",
        MCL_CAP_HTTP_ALLOW_HTTP="1",
        MCL_CAP_HTTP_MAX_BYTES="10",
    ).invocation().bindings["http"]
    limited = small.get_text(url)
    assert not limited.ok
    assert limited.error.code == CAPABILITY_LIMIT_EXCEEDED


def test_http_user_agent_is_neutral_by_default_and_configurable(local_http):
    url, handler = local_http
    handler.size = 0
    handler.delay = 0.0
    handler.last_user_agent = None
    base = {
        "MCL_CAP_HTTP_HOSTS": "127.0.0.1",
        "MCL_CAP_HTTP_ALLOW_PRIVATE": "1",
        "MCL_CAP_HTTP_ALLOW_HTTP": "1",
    }

    neutral = _invocation(_runtime(**base)).bindings["http"]
    assert neutral.get_text(url).ok
    # The open-source runtime must not advertise a product brand.
    assert handler.last_user_agent == "MCL-Capability/1.0"

    branded = _invocation(_runtime(**base, MCL_CAP_HTTP_UA="My-Host/2.0")).bindings["http"]
    assert branded.get_text(url).ok
    assert handler.last_user_agent == "My-Host/2.0"

    blank = _invocation(_runtime(**base, MCL_CAP_HTTP_UA="  ")).bindings["http"]
    assert blank.get_text(url).ok
    assert handler.last_user_agent == "MCL-Capability/1.0"


def test_http_timeout_and_cancellation(local_http):
    url, handler = local_http
    handler.size = 0
    handler.delay = 0.3
    runtime = _runtime(
        MCL_CAP_HTTP_HOSTS="127.0.0.1",
        MCL_CAP_HTTP_ALLOW_PRIVATE="1",
        MCL_CAP_HTTP_ALLOW_HTTP="1",
        MCL_CAP_HTTP_TIMEOUT_MS="50",
    )
    result = _invocation(runtime).bindings["http"].get_text(url)
    assert not result.ok
    assert result.error.code == CAPABILITY_TIMEOUT

    class Cancelled:
        def is_set(self):
            return True

    cancel_budget = ExecutionBudget(cancel_event=Cancelled())
    with pytest.raises(ExecutionControlError) as cancelled:
        _invocation(runtime, budget=cancel_budget).bindings["http"].get_text(url)
    # Budget cancellation is an execution-control failure: a Space cannot
    # swallow it with ``except Exception``.
    assert cancelled.value.code == "EXECUTION_CANCELLED"


def test_capability_audit_records_calls(tmp_path: Path):
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    (allowed / "x.txt").write_text("x", encoding="utf-8")
    runtime = _runtime(MCL_CAP_FILES_ROOTS=str(allowed))
    files = _invocation(runtime).bindings["files"]
    assert files.read_text(str(allowed / "x.txt")).ok
    status = runtime.audit.status()
    assert status["calls"]["files"] == 1
    assert status["recent"][-1]["ok"] is True
    assert status["recent"][-1]["space_id"] == "s"
    assert status["recent"][-1]["method"] == "m"


def test_capability_error_is_available_to_methods():
    error = CapabilityError.from_result(_invocation(_runtime()).bindings["files"].read_text("x"))
    assert error.code == CAPABILITY_UNAVAILABLE
    assert error.message
