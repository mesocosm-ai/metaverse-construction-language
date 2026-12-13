"""Flow syntax v2: lambda, with, builtins, diagnostics and capability requirements."""

from __future__ import annotations

from mcl_sdk.application.runtime.interpreter import (
    Bindings,
    ExecutionBudget,
    ExecutionControlError,
    FlowInterpreter,
    InterpretationError,
)
from mcl_sdk.domain.parser.flow_ir import compile_flow


def _run(code: str, *, inputs=None, globals=None, modules=None, budget=None):
    result = compile_flow(code, inputs=inputs or {})
    assert result.supported, result.reasons
    # Inputs are only used to make names statically known; the runtime values
    # in these tests come from ``globals`` so a fixture (e.g. a manager) is not
    # shadowed by a ``None`` placeholder.
    return FlowInterpreter(
        Bindings(globals=globals or {}, modules=modules or {}),
        budget or ExecutionBudget(),
    ).run(result.ir, {})


class _Manager:
    def __init__(self, log):
        self.log = log

    def __enter__(self):
        self.log.append("enter")
        return "value"

    def __exit__(self, exc_type, exc, tb):
        self.log.append(("exit", exc_type.__name__ if exc_type else None))
        return False


class _Suppressor:
    def __enter__(self):
        return None

    def __exit__(self, *exc):
        return True


def test_lambda_captures_live_enclosing_scope():
    assert _run("x = 1\nf = lambda: x\nx = 2\nreturn f()") == 2


def test_lambda_defaults_are_evaluated_at_creation():
    assert _run("x = 1\nf = lambda value=x: value\nx = 9\nreturn f()") == 1


def test_lambda_parameter_does_not_leak_to_the_outer_scope():
    result = compile_flow("items = [1]\nitems.sort(key=lambda zzz: zzz)\nreturn zzz", inputs={})
    assert not result.supported
    assert any(reason["code"] == "MCS-FLOW-002" for reason in result.reasons)


def test_sorted_key_lambda():
    value = _run(
        "items = [{'n': 2}, {'n': 1}]\n"
        "items.sort(key=lambda item: item['n'])\n"
        "return items"
    )
    assert value == [{"n": 1}, {"n": 2}]


def test_with_enters_exits_and_receives_user_exception():
    log = []
    manager = _Manager(log)
    value = _run(
        "with mgr as value:\n    return value",
        inputs={"mgr": None},
        globals={"mgr": manager},
    )
    assert value == "value"
    assert manager.log == ["enter", ("exit", None)]

    raising = _Manager([])
    result = compile_flow("with mgr:\n    raise ValueError('x')", inputs={"mgr": None})
    assert result.supported
    try:
        FlowInterpreter(Bindings(globals={"mgr": raising})).run(result.ir, {})
    except ValueError:
        pass
    else:  # pragma: no cover - the raise must propagate
        raise AssertionError("ValueError did not propagate")
    assert raising.log == ["enter", ("exit", "ValueError")]


def test_with_suppression_and_return_is_not_suppressed():
    assert _run("with sup:\n    raise ValueError('x')\nreturn 'suppressed'", inputs={"sup": None}, globals={"sup": _Suppressor()}) == "suppressed"
    assert _run("with sup:\n    return 'kept'", inputs={"sup": None}, globals={"sup": _Suppressor()}) == "kept"


def test_ord_chr_and_bytes_constants():
    value = _run(
        "index = 0\n"
        "for char in 'AB':\n"
        "    index = index * 26 + (ord(char) - 64)\n"
        "return {'index': index, 'char': chr(65)}"
    )
    assert value == {"index": 28, "char": "A"}

    import re

    value = _run(
        "import re\np = re.compile(rb'stream')\nreturn p.pattern.hex()",
        modules={"re": re},
    )
    assert value == b"stream".hex()


def test_starred_unpacking_and_raise_from():
    assert _run("first, *rest = [1, 2, 3]\nreturn {'first': first, 'rest': rest}") == {
        "first": 1,
        "rest": [2, 3],
    }
    result = compile_flow(
        "try:\n    raise ValueError('x') from RuntimeError('y')\nexcept ValueError as exc:\n    return str(exc)",
        inputs={},
    )
    assert result.supported, result.reasons
    assert _run("try:\n    raise ValueError('x') from RuntimeError('y')\nexcept ValueError as exc:\n    return str(exc)") == "x"


def test_dynamic_execution_is_rejected_with_a_stable_code():
    for code in ("exec('1+1')", "eval('1+1')", "compile('1+1', '<x>', 'eval')", "__import__('os')"):
        result = compile_flow(code, inputs={})
        assert not result.supported, code
        assert any(reason["code"] == "MCS-FLOW-004" for reason in result.reasons)


def test_classes_decorators_and_generators_are_rejected():
    for code, code_name in (
        ("class C:\n    pass", "MCS-FLOW-004"),
        ("def inner():\n    return 1\nreturn inner()", "MCS-FLOW-001"),
        ("yield 1", "MCS-FLOW-001"),
    ):
        result = compile_flow(code, inputs={})
        assert not result.supported, code
        assert any(reason["code"] == code_name for reason in result.reasons), code


def test_control_errors_cannot_be_swallowed_by_user_except():
    result = compile_flow(
        "try:\n    while True:\n        value = 1\nexcept Exception:\n    return 'swallowed'\nreturn 'done'",
        inputs={},
    )
    assert result.supported
    try:
        FlowInterpreter(Bindings(globals={}), ExecutionBudget(max_steps=20)).run(result.ir, {})
    except ExecutionControlError as exc:
        assert exc.code == "EXECUTION_BUDGET_EXCEEDED"
    else:  # pragma: no cover
        raise AssertionError("budget error was swallowed")


def test_capability_names_are_recorded_without_a_host_config():
    result = compile_flow("return http.get_json(url)", inputs={"url": None})
    assert result.supported, result.reasons
    assert "http" in result.capabilities


def test_lowered_imports_need_the_opt_in_switch():
    code = "import urllib.parse\nreturn urllib.parse.quote('a b')"
    blocked = compile_flow(code, inputs={})
    assert not blocked.supported
    assert any(reason["code"] == "MCS-FLOW-002" for reason in blocked.reasons)

    allowed = compile_flow(code, inputs={}, compat_imports=True)
    assert allowed.supported, allowed.reasons
    assert "urls" in allowed.capabilities

    open_blocked = compile_flow("raw = open('x', 'rb').read()\nreturn raw", inputs={})
    assert not open_blocked.supported
    open_allowed = compile_flow("raw = open('x', 'rb').read()\nreturn raw", inputs={}, compat_imports=True)
    assert open_allowed.supported
    assert "files" in open_allowed.capabilities
