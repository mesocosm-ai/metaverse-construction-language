"""Structured flow IR compilation and interpretation."""

from __future__ import annotations

import asyncio

import pytest

from mcl_sdk.application.runtime.interpreter import (
    Bindings,
    ExecutionBudget,
    ExecutionControlError,
    FlowInterpreter,
    InterpretationError,
)
from mcl_sdk.domain.parser.flow_ir import compile_flow


class Sandbox:
    def __init__(self) -> None:
        self.flag = ""
        self.rows = []
        self.detail = {}

    def helper(self, value: int) -> dict:
        return {"value": value + 1}


class Db:
    def __init__(self) -> None:
        self.records = {"t1": {"id": "t1", "status": "backlog", "_version": 1}}

    def get(self, collection, record_id):
        return dict(self.records[record_id]) if record_id in self.records else None

    def query(self, collection, **kwargs):
        return [dict(record) for record in self.records.values()]

    def update(self, collection, record_id, patch, expected_version=None):
        record = self.records[record_id]
        if expected_version is not None and int(expected_version) != int(record.get("_version", 1)):
            raise ValueError("CONFLICT")
        record.update(patch)
        return dict(record)


def _run(code: str, *, inputs=None, sandbox=None, db=None, budget=None):
    result = compile_flow(code, inputs=inputs or {})
    assert result.supported, result.reasons
    bindings = Bindings(
        globals={"self": sandbox or Sandbox(), "db": db or Db()},
        modules={
            "uuid": __import__("uuid"),
            "json": __import__("json"),
            "datetime": __import__("datetime"),
            "math": __import__("math"),
            "re": __import__("re"),
        },
    )
    return FlowInterpreter(bindings, budget).run(result.ir, inputs or {})


def test_assignments_arithmetic_and_fstrings():
    value = _run(
        """
        total = 0
        for index in range(4):
            total = total + index
        total += 10
        label = f"total={total}"
        quote = f"{{literal}}"
        return {"total": total, "label": label, "quote": quote}
        """
    )
    assert value == {"total": 16, "label": "total=16", "quote": "{literal}"}


def test_conditions_loops_and_control_flow():
    value = _run(
        """
        index = 0
        hits = []
        while index < 6:
            index = index + 1
            if index == 2:
                continue
            if index == 5:
                break
            hits.append(index)
        result = "big" if index > 3 else "small"
        return {"hits": hits, "result": result}
        """
    )
    assert value == {"hits": [1, 3, 4], "result": "big"}


def test_containers_subscripts_slices_and_unpacking():
    value = _run(
        """
        pair = [1, 2]
        first, second = pair
        mapping = {"a": 1, "b": 2}
        mapping["c"] = 3
        text = "abcdef"
        merged = {**mapping, "d": 4}
        numbers = [first, second, *pair]
        return {
            "first": first,
            "second": second,
            "head": text[:2],
            "tail": text[-2:],
            "merged": merged,
            "numbers": numbers,
            "missing": mapping.get("zzz"),
        }
        """
    )
    assert value == {
        "first": 1,
        "second": 2,
        "head": "ab",
        "tail": "ef",
        "merged": {"a": 1, "b": 2, "c": 3, "d": 4},
        "numbers": [1, 2, 1, 2],
        "missing": None,
    }


def test_comprehensions():
    value = _run(
        """
        numbers = [1, 2, 3, 4]
        doubled = [item * 2 for item in numbers if item > 1]
        mapping = {item: item * item for item in numbers}
        unique = {item % 2 for item in numbers}
        return {"doubled": doubled, "mapping": mapping, "unique": sorted(unique)}
        """
    )
    assert value == {"doubled": [4, 6, 8], "mapping": {1: 1, 2: 4, 3: 9, 4: 16}, "unique": [0, 1]}


def test_try_except_finally_and_raise():
    value = _run(
        """
        log = []
        try:
            log.append("try")
            raise ValueError("boom")
        except ValueError as error:
            log.append(str(error))
        finally:
            log.append("finally")
        try:
            missing = 1 / 0
        except ZeroDivisionError:
            log.append("zero")
        return {"log": log}
        """
    )
    assert value == {"log": ["try", "boom", "finally", "zero"]}


def test_host_db_errors_are_catchable():
    value = _run(
        """
        try:
            db.update("tasks", "t1", {"status": "done"}, expected_version=99)
        except ValueError:
            return {"conflict": True}
        return {"conflict": False}
        """
    )
    assert value == {"conflict": True}


def test_method_and_attribute_calls():
    sandbox = Sandbox()
    value = _run(
        """
        self.flag = "set"
        self.rows.append({"id": "r1"})
        result = self.helper(len(self.rows))
        self.detail = {"count": result["value"]}
        return {"flag": self.flag, "detail": self.detail}
        """,
        sandbox=sandbox,
    )
    assert value == {"flag": "set", "detail": {"count": 2}}
    assert sandbox.detail == {"count": 2}


def test_delete_statement():
    sandbox = Sandbox()
    value = _run(
        """
        self.flag = "temp"
        del self.flag
        return {"deleted": True}
        """,
        sandbox=sandbox,
    )
    assert value == {"deleted": True}
    assert "flag" not in sandbox.__dict__


def test_await_over_sync_host_values():
    async def coroutine():
        return {"ok": True}

    result = compile_flow("value = await make()\nreturn value", inputs={"make": None})
    assert result.supported
    assert "'op': 'await'" in str(result.ir.get("body"))

    class Host:
        pass

    host = Host()
    bindings = Bindings(
        globals={"make": coroutine},
        run_awaitable=asyncio.run,
        builtins={},
    )
    interpreter = FlowInterpreter(bindings)
    assert interpreter.run(result.ir, {}) == {"ok": True}

    # Awaiting a plain value is a no-op (the bridge calls are synchronous).
    sync = compile_flow("value = await make()\nreturn value", inputs={"make": None})
    interpreter = FlowInterpreter(Bindings(globals={"make": lambda: 7}, builtins={}))
    assert interpreter.run(sync.ir, {}) == 7


def test_imports_are_limited_to_capabilities():
    ok = compile_flow("import uuid\nreturn {'hex': uuid.uuid4().hex[:8]}", inputs={})
    assert ok.supported
    blocked = compile_flow("import urllib.request\nreturn {'ok': False}", inputs={})
    assert not blocked.supported
    codes = {reason["code"] for reason in blocked.reasons}
    assert "MCS-FLOW-002" in codes
    with_stmt = compile_flow("with open('x') as handle:\n    return handle", inputs={})
    assert not with_stmt.supported


def test_undefined_names_are_rejected_statically():
    result = compile_flow("return missing_value", inputs={})
    assert not result.supported
    assert any(reason["code"] == "MCS-FLOW-002" for reason in result.reasons)
    allowed = compile_flow("return fixed", inputs={"fixed": 1})
    assert allowed.supported


def test_dunder_attribute_access_is_rejected():
    result = compile_flow("return self.__class__", inputs={})
    assert not result.supported
    assert any(reason["code"] == "MCS-FLOW-003" for reason in result.reasons)


def test_unsupported_statements_are_reported():
    for code in (
        "def inner():\n    return 1\nreturn inner()",
        "yield 1",
        "match 1:\n    case 1:\n        return 1",
        "class C:\n    pass",
        "exec('1+1')",
        "eval('1+1')",
        "compile('1+1', '<x>', 'eval')",
    ):
        result = compile_flow(code, inputs={})
        assert not result.supported, code
        assert any(reason["code"] in {"MCS-FLOW-001", "MCS-FLOW-004"} for reason in result.reasons)


def test_lambda_and_with_are_supported():
    lambda_ir = compile_flow("items = [{'n': 2}, {'n': 1}]\nitems.sort(key=lambda item: item['n'])\nreturn items", inputs={})
    assert lambda_ir.supported, lambda_ir.reasons
    value = FlowInterpreter(Bindings(globals={})).run(lambda_ir.ir, {})
    assert value == [{"n": 1}, {"n": 2}]

    class Manager:
        def __enter__(self):
            return "value"

        def __exit__(self, *exc):
            return False

    with_ir = compile_flow("with mgr as value:\n    return value", inputs={"mgr": None})
    assert with_ir.supported, with_ir.reasons
    assert FlowInterpreter(Bindings(globals={"mgr": Manager()})).run(with_ir.ir, {}) == "value"
    assert compile_flow("with mgr as value:\n    return value", inputs={"mgr": None}).supported


def test_step_budget_and_timeout():
    ir = compile_flow("index = 0\nwhile index < 1000:\n    index = index + 1\nreturn index", inputs={})
    assert ir.supported
    with pytest.raises(ExecutionControlError) as budget_error:
        FlowInterpreter(Bindings(globals={}), ExecutionBudget(max_steps=10)).run(ir.ir, {})
    assert budget_error.value.code == "EXECUTION_BUDGET_EXCEEDED"

    ticks = {"now": 0.0}

    def clock() -> float:
        ticks["now"] += 0.01
        return ticks["now"]

    with pytest.raises(ExecutionControlError) as timeout_error:
        FlowInterpreter(
            Bindings(globals={}),
            ExecutionBudget(deadline_ms=1, time_source=clock),
        ).run(ir.ir, {})
    assert timeout_error.value.code == "EXECUTION_TIMEOUT"


def test_cancellation_is_honoured():
    ir = compile_flow("index = 0\nwhile index < 100000:\n    index = index + 1\nreturn index", inputs={})
    assert ir.supported

    class Cancelled:
        def is_set(self) -> bool:
            return True

    with pytest.raises(ExecutionControlError) as error:
        FlowInterpreter(
            Bindings(globals={}),
            ExecutionBudget(cancel_event=Cancelled()),
        ).run(ir.ir, {})
    assert error.value.code == "EXECUTION_CANCELLED"


def test_interpretation_errors_do_not_escape_as_python_crashes():
    ir = compile_flow("return self.flag.nope()", inputs={})
    assert ir.supported
    with pytest.raises(InterpretationError) as error:
        FlowInterpreter(Bindings(globals={"self": Sandbox()})).run(ir.ir, {})
    assert error.value.code == "ATTRIBUTE_NOT_FOUND"
