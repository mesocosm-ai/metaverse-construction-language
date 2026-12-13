"""Runtime contract additions: capability ports, engine, traceback and caps."""

from __future__ import annotations

from pathlib import Path

import pytest

from mcl_sdk.infrastructure.capabilities import CapabilityConfig, CapabilityRuntime
from mcl_sdk.server.runtime import ReferenceRuntime
from mcl_sdk.server.spaces import ReferenceSpaces

MCS = '''
def fetch:
    @input:
        url(String): "u"
    @flow:
        result = http.get_json(url)
        return {"ok": result.ok, "code": result.error.code if not result.ok else ""}

def read_file:
    @input:
        path(String): "p"
    @flow:
        raw = open(path, "rb").read()
        return {"text": raw.decode("utf-8")}

def bad_attr:
    @flow:
        return self.missing_value.nope()

def nested_fail:
    @flow:
        return self.call("bad_attr")

def large_result:
    @flow:
        return {"blob": "x" * 200}

def large_patch:
    @flow:
        self.big = "x" * 200
        return {"ok": True}
'''


def _make_space(root: Path) -> Path:
    target = root / "alpha"
    target.mkdir()
    (target / "SPACE.md").write_text("---\nname: alpha\nruntime: strict\n---\n", encoding="utf-8")
    (target / "main.mcl").write_text("<view>\n</view>\n", encoding="utf-8")
    (target / "main.mcs").write_text(MCS, encoding="utf-8")
    return target


def _runtime(root: Path, *, compat_imports: bool = False, files_root: Path | None = None) -> tuple[ReferenceRuntime, ReferenceSpaces]:
    spaces_root = root / "spaces"
    spaces_root.mkdir(parents=True, exist_ok=True)
    if not (spaces_root / "alpha").exists():
        _make_space(spaces_root)
    env = {}
    if files_root is not None:
        env["MCL_CAP_FILES_ROOTS"] = str(files_root)
    capabilities = CapabilityRuntime(CapabilityConfig.from_env(env))
    runtime = ReferenceRuntime(capabilities=capabilities, compat_imports=compat_imports)
    return runtime, ReferenceSpaces(spaces_root)


def _invoke(runtime, spaces, method: str, args: dict | None = None):
    space = spaces.get("alpha")
    runtime.compile(space)
    return space, runtime.execute(space, method_name=method, args=args or {})


def test_disabled_capability_is_a_stable_result_not_a_crash(tmp_path: Path):
    runtime, spaces = _runtime(tmp_path)
    _, response = _invoke(runtime, spaces, "fetch", {"url": "https://example.com"})
    assert response["isSuccess"] is True
    assert response["methodReturnData"] == {"ok": False, "code": "CAPABILITY_UNAVAILABLE"}


def test_runtime_block_reports_syntax_engine_and_capability_ports(tmp_path: Path):
    runtime, spaces = _runtime(tmp_path)
    space = spaces.get("alpha")
    started = runtime.compile(space)
    runtime_block = started["runtime"]
    assert runtime_block["syntax_version"] == 2
    assert runtime_block["execution_engine"] in {"compiled", "tree"}
    assert runtime_block["capability_ports"]["http"] is False
    assert runtime_block["capability_ports"]["urls"] is True
    assert runtime_block["compat_imports"] is False


def test_lowering_compiles_and_runs_unchanged_source(tmp_path: Path):
    files = tmp_path / "files"
    files.mkdir()
    (files / "note.txt").write_text("hello", encoding="utf-8")
    runtime, spaces = _runtime(tmp_path, compat_imports=True, files_root=files)
    _, response = _invoke(runtime, spaces, "read_file", {"path": str(files / "note.txt")})
    assert response["isSuccess"] is True, response
    assert response["methodReturnData"] == {"text": "hello"}


def test_lowering_off_keeps_the_method_unsupported(tmp_path: Path):
    runtime, spaces = _runtime(tmp_path, compat_imports=False)
    space = spaces.get("alpha")
    signatures = runtime.method_signatures(space)
    read_file = next(item for item in signatures["methods"] if item["name"] == "read_file")
    assert read_file["execution_mode"] == "unsupported"
    assert any("open" in reason["message"] for reason in read_file["unsupported_reasons"])


def test_structured_error_carries_traceback_frames(tmp_path: Path):
    runtime, spaces = _runtime(tmp_path)
    _, response = _invoke(runtime, spaces, "bad_attr")
    assert response["isSuccess"] is False
    error = response["structuredError"]
    assert error["code"] == "ATTRIBUTE_NOT_FOUND"
    assert error["details"]["traceback"][0]["method"] == "bad_attr"


def test_nested_failure_keeps_both_method_frames(tmp_path: Path):
    runtime, spaces = _runtime(tmp_path)
    _, response = _invoke(runtime, spaces, "nested_fail")
    assert response["isSuccess"] is False
    frames = response["structuredError"]["details"]["traceback"]
    methods = [frame["method"] for frame in frames]
    assert "nested_fail" in methods
    assert "bad_attr" in methods


def test_result_and_patch_caps(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("MCL_EXEC_MAX_RESULT_BYTES", "10")
    runtime, spaces = _runtime(tmp_path)
    _, response = _invoke(runtime, spaces, "large_result")
    assert response["isSuccess"] is False
    assert response["structuredError"]["code"] == "RESULT_TOO_LARGE"

    monkeypatch.setenv("MCL_EXEC_MAX_RESULT_BYTES", "8000000")
    monkeypatch.setenv("MCL_EXEC_MAX_PATCH_BYTES", "10")
    runtime2, spaces2 = _runtime(tmp_path / "two")
    _, response2 = _invoke(runtime2, spaces2, "large_patch")
    assert response2["isSuccess"] is False
    assert response2["structuredError"]["code"] == "STATE_PATCH_TOO_LARGE"


def test_engine_can_be_switched_per_runtime(tmp_path: Path):
    runtime, spaces = _runtime(tmp_path)
    runtime.executor.engine = "tree"
    _, tree_response = _invoke(runtime, spaces, "fetch", {"url": "https://example.com"})
    assert tree_response["invocation"]["engine"] == "tree"

    runtime2, spaces2 = _runtime(tmp_path / "two")
    runtime2.executor.engine = "compiled"
    _, compiled_response = _invoke(runtime2, spaces2, "fetch", {"url": "https://example.com"})
    assert compiled_response["invocation"]["engine"] == "compiled"
    assert tree_response["methodReturnData"] == compiled_response["methodReturnData"]


def test_capability_information_diagnostic(tmp_path: Path):
    runtime, spaces = _runtime(tmp_path)
    started = runtime.compile(spaces.get("alpha"))
    codes = {item["code"] for item in started["diagnostics"]}
    assert "MCS-CAP-001" in codes
