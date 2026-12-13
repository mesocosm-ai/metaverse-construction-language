"""Compiled closure engine: parity with the tree interpreter and limits."""

from __future__ import annotations

import asyncio
import re

import pytest

from mcl_sdk.application.runtime.compiled import CompiledFlowInterpreter, compile_program
from mcl_sdk.application.runtime.interpreter import (
    Bindings,
    ExecutionBudget,
    ExecutionControlError,
    FlowInterpreter,
    InterpretationError,
    Scope,
)
from mcl_sdk.domain.parser.flow_ir import compile_flow

MODULES = {"re": re}


def _both(code: str, *, inputs=None, sandbox=None, budget_factory=None):
    result = compile_flow(code, inputs=inputs or {})
    assert result.supported, result.reasons
    inputs = inputs or {}
    tree = FlowInterpreter(
        Bindings(globals=sandbox or {}, modules=MODULES),
        (budget_factory or ExecutionBudget)(),
    ).run(result.ir, {})
    compiled = CompiledFlowInterpreter(
        Bindings(globals=sandbox or {}, modules=MODULES),
        (budget_factory or ExecutionBudget)(),
    ).run(result.ir, {})
    assert tree == compiled, (code, tree, compiled)
    return tree


def test_parity_arithmetic_control_flow_and_fstrings():
    assert _both(
        "total = 0\n"
        "for index in range(5):\n"
        "    if index == 2:\n"
        "        continue\n"
        "    total += index\n"
        "label = f'total={total:>3}'\n"
        "return {'total': total, 'label': label}"
    ) == {"total": 8, "label": "total=  8"}


def test_parity_containers_slices_unpacking_and_comprehensions():
    assert _both(
        "pair = [1, 2]\n"
        "first, *rest = pair\n"
        "mapping = {'a': 1}\n"
        "merged = {**mapping, 'b': 2}\n"
        "text = 'abcdef'\n"
        "squares = [item * item for item in range(4) if item > 0]\n"
        "return {'first': first, 'rest': rest, 'merged': merged, 'slice': text[1:4], 'squares': squares}"
    ) == {"first": 1, "rest": [2], "merged": {"a": 1, "b": 2}, "slice": "bcd", "squares": [1, 4, 9]}


def test_parity_try_finally_and_host_errors():
    class Db:
        def update(self, *args, **kwargs):
            raise ValueError("CONFLICT")

    assert _both(
        "try:\n    db.update('tasks', 't1')\nexcept ValueError as exc:\n    return {'error': str(exc)}\nfinally:\n    pass",
        sandbox={"db": Db()},
    ) == {"error": "CONFLICT"}


def test_parity_lambda_closure_and_with():
    class Manager:
        def __enter__(self):
            return "value"

        def __exit__(self, *exc):
            return False

    assert _both("x = 1\nf = lambda: x\nx = 2\nreturn f()") == 2
    assert _both("with mgr as value:\n    return value", inputs={"mgr": None}, sandbox={"mgr": Manager()}) == "value"


def test_compiled_engine_budget_and_cancellation_are_control_errors():
    ir = compile_flow("index = 0\nwhile index < 1000:\n    index += 1\nreturn index", inputs={})
    assert ir.supported
    with pytest.raises(ExecutionControlError) as error:
        CompiledFlowInterpreter(Bindings(globals={}), ExecutionBudget(max_steps=10)).run(ir.ir, {})
    assert error.value.code == "EXECUTION_BUDGET_EXCEEDED"

    class Cancelled:
        def is_set(self):
            return True

    with pytest.raises(ExecutionControlError) as cancelled:
        CompiledFlowInterpreter(Bindings(globals={}), ExecutionBudget(cancel_event=Cancelled())).run(ir.ir, {})
    assert cancelled.value.code == "EXECUTION_CANCELLED"


def test_compiled_engine_await_bridge():
    async def value():
        return {"ok": True}

    result = compile_flow("value = await make()\nreturn value", inputs={"make": None})
    assert result.supported
    bindings = Bindings(globals={"make": value}, run_awaitable=asyncio.run, builtins={})
    assert CompiledFlowInterpreter(bindings).run(result.ir, {}) == {"ok": True}


def test_compiled_engine_attaches_method_frames():
    result = compile_flow("return self.flag.nope()", inputs={})
    assert result.supported

    class Sandbox:
        flag = object()

    with pytest.raises(InterpretationError) as error:
        CompiledFlowInterpreter(
            Bindings(globals={"self": Sandbox()}),
            method_name="broken",
            namespace="service",
        ).run(result.ir, {})
    assert error.value.code == "ATTRIBUTE_NOT_FOUND"
    assert error.value.frames
    assert error.value.frames[0]["method"] == "broken"


def test_compile_program_rejects_unknown_ir_versions():
    with pytest.raises(InterpretationError) as error:
        compile_program({"version": 99, "body": []})
    assert error.value.code == "MCS-FLOW-001"


def test_scope_lookup_walks_parent_scopes():
    parent = {"a": 1}
    child = Scope({"b": 2}, parent=parent)
    assert child.lookup("a") == (True, 1)
    assert child.lookup("b") == (True, 2)
    assert child.lookup("missing") == (False, None)
