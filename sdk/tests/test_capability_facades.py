"""Compatibility lowering façades: unchanged corpus snippets compile and run."""

from __future__ import annotations

import json
import threading
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from mcl_sdk.application.runtime.interpreter import Bindings, ExecutionBudget, FlowInterpreter
from mcl_sdk.infrastructure.capabilities import CapabilityConfig, CapabilityRuntime
from mcl_sdk.domain.parser.flow_ir import compile_flow


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 - stdlib
        payload = json.dumps({"ok": True}).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *args):
        return


@pytest.fixture()
def local_server():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def _bindings(root: Path, **env) -> Bindings:
    values = {
        "MCL_CAP_FILES_ROOTS": str(root),
        "MCL_CAP_HTTP_HOSTS": "127.0.0.1",
        "MCL_CAP_HTTP_ALLOW_PRIVATE": "1",
        "MCL_CAP_HTTP_ALLOW_HTTP": "1",
    }
    values.update(env)
    runtime = CapabilityRuntime(CapabilityConfig.from_env(values))
    invocation = runtime.invocation(ExecutionBudget(), {"space_id": "s", "method_name": "m"}, compat_imports=True)
    modules = {"re": __import__("re"), "json": json}
    modules.update(invocation.facade_modules)
    return Bindings(
        globals={},
        modules=modules,
        capabilities=invocation.bindings,
        extra_builtins=invocation.extra_builtins,
        extra_exceptions=invocation.extra_exceptions,
    )


def _run(bindings: Bindings, code: str, **inputs):
    result = compile_flow(code, inputs={key: None for key in inputs}, compat_imports=True)
    assert result.supported, result.reasons
    return FlowInterpreter(bindings, ExecutionBudget()).run(result.ir, inputs)


def test_open_reads_text_and_binary(tmp_path: Path):
    source = tmp_path / "note.txt"
    source.write_text("hello", encoding="utf-8")
    bindings = _bindings(tmp_path)
    assert _run(bindings, 'raw = open(path, "rb").read()\nreturn raw.decode("utf-8")', path=str(source)) == "hello"
    assert _run(bindings, 'return open(path, encoding="utf-8").read()', path=str(source)) == "hello"
    with pytest.raises(Exception):
        _run(bindings, 'return open(path, "w").write("x")', path=str(source))


def test_csv_and_io_snippet(tmp_path: Path):
    source = tmp_path / "demo.csv"
    source.write_text("a,b\n1,2\n", encoding="utf-8")
    bindings = _bindings(tmp_path)
    value = _run(
        bindings,
        "import csv\n"
        "import io\n"
        "text = open(path, encoding='utf-8').read()\n"
        "rows = []\n"
        "for row in csv.reader(io.StringIO(text)):\n"
        "    rows.append(row)\n"
        "return rows",
        path=str(source),
    )
    assert value == [["a", "b"], ["1", "2"]]


def test_html_and_zlib(tmp_path: Path):
    bindings = _bindings(tmp_path)
    assert _run(bindings, 'import html as html_module\nreturn html_module.unescape("&amp;")') == "&"
    compressed = zlib.compress(b"payload")
    (tmp_path / "data.bin").write_bytes(compressed)
    value = _run(
        bindings,
        "import zlib\nraw = open(path, 'rb').read()\nreturn zlib.decompress(raw).decode('utf-8')",
        path=str(tmp_path / "data.bin"),
    )
    assert value == "payload"


def test_zipfile_and_xml_snippet(tmp_path: Path):
    import io
    import zipfile

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("a.txt", "hello")
        archive.writestr("x.xml", '<root><item name="n">text</item></root>')
    (tmp_path / "demo.zip").write_bytes(buffer.getvalue())
    bindings = _bindings(tmp_path)
    value = _run(
        bindings,
        "import zipfile\n"
        "import xml.etree.ElementTree as ET\n"
        "archive = zipfile.ZipFile(path)\n"
        "names = archive.namelist()\n"
        "root = ET.fromstring(archive.read('x.xml'))\n"
        "archive.close()\n"
        "return {'names': names, 'text': root[0].text}",
        path=str(tmp_path / "demo.zip"),
    )
    assert sorted(value["names"]) == ["a.txt", "x.xml"]
    assert value["text"] == "text"


def test_urllib_request_with_context_manager_and_parse(local_server):
    bindings = _bindings(Path("/tmp"))
    value = _run(
        bindings,
        "import urllib.request\n"
        "import urllib.parse\n"
        "import json\n"
        "request = urllib.request.Request(url, headers={'User-Agent': 'x'})\n"
        "with urllib.request.urlopen(request, timeout=5) as response:\n"
        "    data = json.loads(response.read().decode('utf-8'))\n"
        "return {'data': data, 'quoted': urllib.parse.quote('a b')}",
        url=local_server,
    )
    assert value["data"]["ok"] is True
    assert value["quoted"] == "a%20b"


def test_os_path_snippet(tmp_path: Path):
    source = tmp_path / "note.md"
    source.write_text("# n", encoding="utf-8")
    bindings = _bindings(tmp_path)
    value = _run(
        bindings,
        "import os\n"
        "base = os.path.basename(path)\n"
        "stem, ext = os.path.splitext(base)\n"
        "return {'exists': os.path.isfile(path), 'stem': stem, 'ext': ext}",
        path=str(source),
    )
    assert value == {"exists": True, "stem": "note", "ext": ".md"}
