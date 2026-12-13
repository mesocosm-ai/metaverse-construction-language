"""Compiled closure runtime for the structured flow IR.

The tree interpreter in :mod:`mcl_sdk.application.runtime.interpreter` walks a
JSON instruction tree on every call.  This module compiles the same closed IR
into a small program of Python closures once per method (the executor caches
it), so execution no longer dispatches on ``op`` strings per step.

Semantics are intentionally identical to the tree interpreter: both use the
same :class:`Bindings`, :class:`ExecutionBudget`, operator tables and signals.
The compiled path exists so the benchmark can compare the two implementations
honestly, not to introduce a second language.
"""

from __future__ import annotations

import inspect
import operator
from typing import Any, Callable, Dict, List, Mapping, Optional

from ...domain.parser.flow_ir import FLOW_IR_VERSION
from .interpreter import (
    Bindings,
    ExecutionBudget,
    ExecutionControlError,
    InterpretationError,
    Scope,
    _BINARY_OPERATORS,
    _COMPARE_OPERATORS,
    _BreakSignal,
    _ContinueSignal,
    _RaiseSignal,
    _ReturnSignal,
    _is_awaitable,
)

Frame = Any


class _CompiledClosure:
    """A compiled ``lambda`` value."""

    __slots__ = ("interpreter", "params", "body", "defining_scope", "line")

    def __init__(
        self,
        interpreter: "CompiledFlowInterpreter",
        params: List[tuple[str, Any]],
        body: Callable[[Frame], Any],
        defining_scope: Any,
        line: int = 0,
    ) -> None:
        self.interpreter = interpreter
        self.params = params
        self.body = body
        self.defining_scope = defining_scope
        self.line = int(line or 0)

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        from .interpreter import _MISSING

        values: Dict[str, Any] = {}
        params = self.params
        if len(args) > len(params):
            raise TypeError(f"lambda 期望最多 {len(params)} 个位置参数，实际 {len(args)} 个")
        for index, (name, default) in enumerate(params):
            if index < len(args):
                values[name] = args[index]
            elif name in kwargs:
                values[name] = kwargs[name]
            elif default is not _MISSING:
                values[name] = default
            else:
                raise TypeError(f"lambda 缺少参数 {name}")
        extra = set(kwargs) - {name for name, _ in params}
        if extra:
            raise TypeError(f"lambda 收到未知参数 {sorted(extra)}")
        scope = Scope(values, parent=self.defining_scope)
        self.interpreter.budget.tick(self.line)
        frame = _Frame(self.interpreter, scope)
        return self.body(frame)


class _Frame:
    """One executing frame: local scope plus the interpreter it belongs to."""

    __slots__ = ("interpreter", "local", "line", "op")

    def __init__(self, interpreter: "CompiledFlowInterpreter", local: Any) -> None:
        self.interpreter = interpreter
        self.local = local
        self.line = 0
        self.op = ""


class _Program:
    __slots__ = ("body", "version")

    def __init__(self, body: Callable[[Frame], None], version: int) -> None:
        self.body = body
        self.version = int(version)


def compile_program(ir: Mapping[str, Any]) -> _Program:
    version = int((ir or {}).get("version") or 0)
    if version != FLOW_IR_VERSION:
        raise InterpretationError(
            "MCS-FLOW-001",
            f"不支持的 Flow IR 版本 {version}（当前 {FLOW_IR_VERSION}）",
        )
    body = _compile_block(list(ir.get("body") or []))
    return _Program(body, version)


class CompiledFlowInterpreter:
    """Execute a compiled flow program against a :class:`Bindings` scope."""

    def __init__(
        self,
        bindings: Bindings,
        budget: Optional[ExecutionBudget] = None,
        *,
        method_name: str = "",
        namespace: str = "",
        program: Optional[_Program] = None,
    ) -> None:
        self.bindings = bindings
        self.budget = budget or ExecutionBudget()
        self.method_name = str(method_name or "")
        self.namespace = str(namespace or "")
        self.program = program
        self.current_line = 0
        self.current_op = ""

    def run(self, ir: Mapping[str, Any], inputs: Optional[Mapping[str, Any]] = None) -> Any:
        program = self.program or compile_program(ir or {})
        frame = _Frame(self, dict(inputs or {}))
        try:
            program.body(frame)
        except _ReturnSignal as signal:
            return signal.value
        except _RaiseSignal as signal:
            if isinstance(signal.value, BaseException):
                raise signal.value from signal.cause
            raise InterpretationError(
                "MCS-FLOW-001",
                f"raise 的值不是异常对象: {type(signal.value).__name__}",
                self.current_line,
            )
        except (InterpretationError, ExecutionControlError) as exc:
            self._attach_frame(exc)
            raise
        return None

    def _attach_frame(self, error: Any) -> None:
        frame = {
            "namespace": self.namespace,
            "method": self.method_name,
            "line": int(getattr(error, "line", 0) or self.current_line or 0),
            "op": self.current_op,
        }
        frames = getattr(error, "frames", None) or []
        if not frames or frames[0] != frame:
            error.frames = [frame] + list(frames)

    # -- shared helpers --------------------------------------------------
    def assign(self, target: Callable[[Frame, Any], None], value: Any, frame: _Frame) -> None:
        target(frame, value)

    def resolve(self, name: str, frame: _Frame) -> Any:
        try:
            return self.bindings.resolve(name, frame.local)
        except InterpretationError as exc:
            raise InterpretationError(exc.code, exc.message, frame.line) from exc

    def get_attribute(self, owner: Any, name: str, frame: _Frame) -> Any:
        if not name or name.startswith("__"):
            raise InterpretationError("ATTRIBUTE_FORBIDDEN", f"禁止访问属性 {name}", frame.line)
        try:
            return getattr(owner, name)
        except AttributeError:
            if isinstance(owner, Mapping) and name in owner:
                return owner[name]
            raise InterpretationError(
                "ATTRIBUTE_NOT_FOUND",
                f"{type(owner).__name__} 没有属性 {name}",
                frame.line,
            )

    def await_value(self, value: Any) -> Any:
        if _is_awaitable(value):
            return self.bindings.run_awaitable(value)
        return value


# ---------------------------------------------------------------------------
# Targets
# ---------------------------------------------------------------------------


def _compile_target(node: Mapping[str, Any]) -> Callable[[Frame, Any], None]:
    op = (node or {}).get("op")
    if op == "name_target":
        name = str(node.get("id"))

        def assign_name(frame: _Frame, value: Any) -> None:
            if isinstance(frame.local, Scope):
                frame.local.set(name, value)
            else:
                frame.local[name] = value

        return assign_name
    if op == "attr_target":
        owner_expr = _compile_expr(node.get("value"))
        attr_name = str(node.get("name"))

        def assign_attr(frame: _Frame, value: Any) -> None:
            owner = owner_expr(frame)
            if not attr_name or attr_name.startswith("__"):
                raise InterpretationError("ATTRIBUTE_FORBIDDEN", f"禁止访问属性 {attr_name}", frame.line)
            try:
                setattr(owner, attr_name, value)
            except AttributeError as exc:
                raise InterpretationError("ATTRIBUTE_NOT_FOUND", str(exc), frame.line) from exc

        return assign_attr
    if op == "index_target":
        owner_expr = _compile_expr(node.get("value"))
        index_expr = _compile_expr(node.get("index"))

        def assign_index(frame: _Frame, value: Any) -> None:
            owner = owner_expr(frame)
            index = index_expr(frame)
            try:
                owner[index] = value
            except Exception as exc:  # noqa: BLE001
                raise InterpretationError("MCS-FLOW-001", f"不可赋值的下标: {exc}", frame.line) from exc

        return assign_index
    if op == "tuple_target":
        items = list(node.get("items") or [])
        star_index = int(node.get("star_index") or -1)
        assigners = [_compile_target(item) for item in items]

        def assign_tuple(frame: _Frame, value: Any) -> None:
            try:
                values = list(value)
            except TypeError as exc:
                raise InterpretationError("MCS-FLOW-001", f"无法解包赋值: {exc}", frame.line) from exc
            if star_index < 0:
                if len(values) != len(assigners):
                    raise InterpretationError(
                        "MCS-FLOW-001",
                        f"解包数量不匹配: 期望 {len(assigners)}，实际 {len(values)}",
                        frame.line,
                    )
                for assigner, item_value in zip(assigners, values):
                    assigner(frame, item_value)
                return
            tail = len(assigners) - star_index - 1
            if len(values) < star_index + tail:
                raise InterpretationError(
                    "MCS-FLOW-001",
                    f"解包数量不足: 至少 {star_index + tail}，实际 {len(values)}",
                    frame.line,
                )
            for index in range(star_index):
                assigners[index](frame, values[index])
            assigners[star_index](frame, values[star_index:len(values) - tail])
            for offset in range(tail):
                assigners[star_index + 1 + offset](frame, values[len(values) - tail + offset])

        return assign_tuple
    raise InterpretationError("MCS-FLOW-001", f"不支持的赋值目标 {op}")


# ---------------------------------------------------------------------------
# Statements
# ---------------------------------------------------------------------------


def _compile_block(statements: List[Mapping[str, Any]]) -> Callable[[Frame], None]:
    compiled = [_compile_stmt(statement) for statement in statements]

    def run_block(frame: _Frame) -> None:
        for statement in compiled:
            statement(frame)

    return run_block


def _compile_stmt(node: Mapping[str, Any]) -> Callable[[Frame], None]:
    op = node.get("op")
    line = int(node.get("line") or 0)

    def mark(frame: _Frame) -> None:
        frame.line = line
        frame.op = str(op or "")

    if op == "assign":
        value_expr = _compile_expr(node.get("value"))
        targets = [_compile_target(target) for target in node.get("targets") or []]

        def run_assign(frame: _Frame) -> None:
            mark(frame)
            frame.interpreter.budget.tick(line)
            value = value_expr(frame)
            for target in targets:
                target(frame, value)

        return run_assign
    if op == "augassign":
        target_node = node.get("target")
        target = _compile_target(target_node)
        value_expr = _compile_expr(node.get("value"))
        function = _BINARY_OPERATORS.get(str(node.get("operator")))

        def run_augassign(frame: _Frame) -> None:
            mark(frame)
            frame.interpreter.budget.tick(line)
            current = _read_target(target_node, frame)
            right = value_expr(frame)
            if function is None:
                raise InterpretationError(
                    "MCS-FLOW-001",
                    f"不支持的自增运算符 {node.get('operator')}",
                    line,
                )
            target(frame, function(current, right))

        return run_augassign
    if op == "if":
        test = _compile_expr(node.get("test"))
        body = _compile_block(list(node.get("body") or []))
        orelse = _compile_block(list(node.get("orelse") or []))

        def run_if(frame: _Frame) -> None:
            mark(frame)
            frame.interpreter.budget.tick(line)
            (body if bool(test(frame)) else orelse)(frame)

        return run_if
    if op == "for":
        target = _compile_target(node.get("target"))
        iterable = _compile_expr(node.get("iter"))
        body = _compile_block(list(node.get("body") or []))

        def run_for(frame: _Frame) -> None:
            mark(frame)
            frame.interpreter.budget.tick(line)
            values = iterable(frame)
            try:
                for item in values:
                    frame.interpreter.budget.tick(line)
                    target(frame, item)
                    try:
                        body(frame)
                    except _ContinueSignal:
                        continue
                    except _BreakSignal:
                        break
            except TypeError as exc:
                raise InterpretationError("MCS-FLOW-001", f"不可迭代: {exc}", line) from exc

        return run_for
    if op == "while":
        test = _compile_expr(node.get("test"))
        body = _compile_block(list(node.get("body") or []))

        def run_while(frame: _Frame) -> None:
            mark(frame)
            while bool(test(frame)):
                frame.interpreter.budget.tick(line)
                try:
                    body(frame)
                except _ContinueSignal:
                    continue
                except _BreakSignal:
                    break

        return run_while
    if op == "break":

        def run_break(frame: _Frame) -> None:
            mark(frame)
            raise _BreakSignal()

        return run_break
    if op == "continue":

        def run_continue(frame: _Frame) -> None:
            mark(frame)
            raise _ContinueSignal()

        return run_continue
    if op == "return":
        value_expr = _compile_expr(node.get("value")) if node.get("value") is not None else None

        def run_return(frame: _Frame) -> None:
            mark(frame)
            frame.interpreter.budget.tick(line)
            raise _ReturnSignal(value_expr(frame) if value_expr is not None else None)

        return run_return
    if op == "raise":
        exc_expr = _compile_expr(node.get("exc")) if node.get("exc") is not None else None
        cause_expr = _compile_expr(node.get("cause")) if node.get("cause") is not None else None

        def run_raise(frame: _Frame) -> None:
            mark(frame)
            frame.interpreter.budget.tick(line)
            if exc_expr is None:
                raise _RaiseSignal(Exception())
            cause = cause_expr(frame) if cause_expr is not None else None
            value = exc_expr(frame)
            if cause is not None:
                try:
                    value.__cause__ = cause
                except Exception:  # pragma: no cover - defensive
                    pass
            raise _RaiseSignal(value, cause)

        return run_raise
    if op == "try":
        return _compile_try(node, mark)
    if op == "import":
        return _compile_import(node, mark)
    if op == "expr":
        value_expr = _compile_expr(node.get("value"))

        def run_expr(frame: _Frame) -> None:
            mark(frame)
            frame.interpreter.budget.tick(line)
            value_expr(frame)

        return run_expr
    if op == "delete":
        targets = [_compile_delete(node_target) for node_target in node.get("targets") or []]

        def run_delete(frame: _Frame) -> None:
            mark(frame)
            frame.interpreter.budget.tick(line)
            for target in targets:
                target(frame)

        return run_delete
    if op == "pass":

        def run_pass(frame: _Frame) -> None:
            mark(frame)
            frame.interpreter.budget.tick(line)

        return run_pass
    if op == "with":
        return _compile_with(node, mark)
    raise InterpretationError("MCS-FLOW-001", f"不支持的指令 {op}", line)


def _compile_try(node: Mapping[str, Any], mark: Callable[[Frame], None]) -> Callable[[Frame], None]:
    body = _compile_block(list(node.get("body") or []))
    orelse = _compile_block(list(node.get("orelse") or []))
    finalbody = _compile_block(list(node.get("finalbody") or []))
    handlers: List[tuple[Optional[Callable[[Frame], Any]], Optional[str], Callable[[Frame], None]]] = []
    for handler in node.get("handlers") or []:
        type_expr = _compile_expr(handler.get("type")) if handler.get("type") is not None else None
        handlers.append((type_expr, handler.get("name"), _compile_block(list(handler.get("body") or []))))

    def run_try(frame: _Frame) -> None:
        mark(frame)
        handled = False
        try:
            body(frame)
        except (_ReturnSignal, _BreakSignal, _ContinueSignal, ExecutionControlError):
            raise
        except BaseException as exc:  # noqa: BLE001 - user-level try/except
            error = exc.value if isinstance(exc, _RaiseSignal) else exc
            for type_expr, name, handler_body in handlers:
                if type_expr is None:
                    matched = True
                else:
                    expected = type_expr(frame)
                    try:
                        matched = isinstance(error, expected)
                    except TypeError:
                        matched = False
                if matched:
                    if name:
                        if isinstance(frame.local, Scope):
                            frame.local.set(str(name), error)
                        else:
                            frame.local[str(name)] = error
                    handler_body(frame)
                    handled = True
                    break
            if not handled:
                raise
        else:
            orelse(frame)
        finally:
            finalbody(frame)

    return run_try


def _compile_import(node: Mapping[str, Any], mark: Callable[[Frame], None]) -> Callable[[Frame], None]:
    module_name = str(node.get("module") or "")
    names = list(node.get("names") or [])
    line = int(node.get("line") or 0)

    def run_import(frame: _Frame) -> None:
        mark(frame)
        if module_name:
            module = frame.interpreter.bindings.resolve_module(module_name)
            for alias in names:
                name = str(alias.get("name") or "")
                bound = str(alias.get("as") or name)
                try:
                    _bind_import(frame, bound, getattr(module, name))
                except AttributeError as exc:
                    raise InterpretationError(
                        "CAPABILITY_UNAVAILABLE",
                        f"{module_name} 不提供 {name}",
                        line,
                    ) from exc
            return
        for alias in names:
            full = str(alias.get("name") or "")
            if not full:
                continue
            root = full.split(".")[0]
            bound = str(alias.get("as") or root)
            if "." in full and alias.get("as"):
                _bind_import(frame, bound, frame.interpreter.bindings.resolve_module(full))
            else:
                _bind_import(frame, bound, frame.interpreter.bindings.resolve_module(root))

    return run_import


def _bind_import(frame: _Frame, name: str, value: Any) -> None:
    if isinstance(frame.local, Scope):
        frame.local.set(name, value)
    else:
        frame.local[name] = value


def _compile_delete(node: Mapping[str, Any]) -> Callable[[Frame], None]:
    op = node.get("op")
    if op == "name_target":
        name = str(node.get("id"))

        def delete_name(frame: _Frame) -> None:
            if isinstance(frame.local, Scope):
                frame.local.pop(name)
            else:
                frame.local.pop(name, None)

        return delete_name
    if op == "attr_target":
        owner_expr = _compile_expr(node.get("value"))
        attr_name = str(node.get("name"))

        def delete_attr(frame: _Frame) -> None:
            owner = owner_expr(frame)
            if not attr_name or attr_name.startswith("__"):
                raise InterpretationError("ATTRIBUTE_FORBIDDEN", f"禁止访问属性 {attr_name}", frame.line)
            try:
                delattr(owner, attr_name)
            except AttributeError as exc:
                raise InterpretationError("ATTRIBUTE_NOT_FOUND", str(exc), frame.line) from exc

        return delete_attr
    if op == "index_target":
        owner_expr = _compile_expr(node.get("value"))
        index_expr = _compile_expr(node.get("index"))

        def delete_index(frame: _Frame) -> None:
            owner = owner_expr(frame)
            index = index_expr(frame)
            try:
                del owner[index]
            except Exception as exc:  # noqa: BLE001
                raise InterpretationError("MCS-FLOW-001", f"不可删除的下标: {exc}", frame.line) from exc

        return delete_index
    raise InterpretationError("MCS-FLOW-001", f"不支持的删除目标 {op}")


def _compile_with(node: Mapping[str, Any], mark: Callable[[Frame], None]) -> Callable[[Frame], None]:
    items = []
    for item in node.get("items") or []:
        context = _compile_expr(item.get("context"))
        target = _compile_target(item.get("optional_vars")) if item.get("optional_vars") is not None else None
        items.append((context, target))
    body = _compile_block(list(node.get("body") or []))

    def run_with(frame: _Frame) -> None:
        mark(frame)

        def enter(index: int) -> None:
            if index >= len(items):
                body(frame)
                return
            context, target = items[index]
            manager = context(frame)
            enter_method = getattr(manager, "__enter__", None)
            if not callable(enter_method):
                raise InterpretationError(
                    "MCS-FLOW-001",
                    f"with 上下文不可用: {type(manager).__name__} 没有 __enter__",
                )
            value = enter_method()
            if target is not None:
                target(frame, value)
            try:
                enter(index + 1)
            except (ExecutionControlError, _ReturnSignal, _BreakSignal, _ContinueSignal):
                _exit(manager, None, None, None)
                raise
            except BaseException as exc:  # noqa: BLE001 - user-level with
                error = exc.value if isinstance(exc, _RaiseSignal) else exc
                if _exit(manager, type(error), error, getattr(error, "__traceback__", None)):
                    return
                raise
            else:
                _exit(manager, None, None, None)

        enter(0)

    return run_with


def _exit(manager: Any, exc_type: Any, exc: Any, tb: Any) -> bool:
    exit_method = getattr(manager, "__exit__", None)
    if not callable(exit_method):
        return False
    try:
        return bool(exit_method(exc_type, exc, tb))
    except (ExecutionControlError, _ReturnSignal, _BreakSignal, _ContinueSignal):
        raise
    except BaseException:
        return False


def _read_target(node: Mapping[str, Any], frame: _Frame) -> Any:
    op = node.get("op")
    if op == "name_target":
        name = str(node.get("id"))
        try:
            return frame.interpreter.bindings.resolve(name, frame.local)
        except InterpretationError:
            if isinstance(frame.local, Scope):
                frame.local.set(name, None)
            else:
                frame.local[name] = None
            return None
    if op == "attr_target":
        owner_expr = _compile_expr(node.get("value"))
        return frame.interpreter.get_attribute(owner_expr(frame), str(node.get("name")), frame)
    if op == "index_target":
        owner_expr = _compile_expr(node.get("value"))
        index_expr = _compile_expr(node.get("index"))
        return owner_expr(frame)[index_expr(frame)]
    raise InterpretationError("MCS-FLOW-001", f"不支持的自增目标 {op}")


# ---------------------------------------------------------------------------
# Expressions
# ---------------------------------------------------------------------------


def _compile_expr(node: Optional[Mapping[str, Any]]) -> Callable[[Frame], Any]:
    if node is None:
        return lambda frame: None
    op = node.get("op")
    line = int(node.get("line") or 0)

    if op == "const":
        value = node.get("value")

        def const(frame: _Frame) -> Any:
            frame.interpreter.current_line = line or frame.interpreter.current_line
            return value

        return const
    if op == "bytes":
        raw = bytes.fromhex(str(node.get("hex") or ""))

        def bytes_value(frame: _Frame) -> Any:
            frame.interpreter.current_line = line or frame.interpreter.current_line
            return raw

        return bytes_value
    if op == "name":
        name = str(node.get("id"))

        def name_value(frame: _Frame) -> Any:
            frame.interpreter.current_line = line or frame.interpreter.current_line
            return frame.interpreter.resolve(name, frame)

        return name_value
    if op == "attr":
        owner_expr = _compile_expr(node.get("value"))
        attr_name = str(node.get("name"))

        def attr_value(frame: _Frame) -> Any:
            frame.interpreter.current_line = line or frame.interpreter.current_line
            return frame.interpreter.get_attribute(owner_expr(frame), attr_name, frame)

        return attr_value
    if op == "subscript":
        owner_expr = _compile_expr(node.get("value"))
        index_expr = _compile_expr(node.get("index"))

        def subscript(frame: _Frame) -> Any:
            frame.interpreter.current_line = line or frame.interpreter.current_line
            return owner_expr(frame)[index_expr(frame)]

        return subscript
    if op == "slice":
        lower = _compile_expr(node.get("lower")) if node.get("lower") is not None else None
        upper = _compile_expr(node.get("upper")) if node.get("upper") is not None else None
        step = _compile_expr(node.get("step")) if node.get("step") is not None else None

        def slice_value(frame: _Frame) -> Any:
            frame.interpreter.current_line = line or frame.interpreter.current_line
            return slice(
                lower(frame) if lower is not None else None,
                upper(frame) if upper is not None else None,
                step(frame) if step is not None else None,
            )

        return slice_value
    if op == "call":
        function_expr = _compile_expr(node.get("func"))
        arg_exprs: List[tuple[bool, Callable[[Frame], Any]]] = []
        for argument in node.get("args") or []:
            if argument.get("op") == "starred":
                arg_exprs.append((True, _compile_expr(argument.get("value"))))
            else:
                arg_exprs.append((False, _compile_expr(argument)))
        kw_exprs: List[tuple[Optional[str], Callable[[Frame], Any]]] = [
            (keyword.get("name"), _compile_expr(keyword.get("value")))
            for keyword in node.get("kwargs") or []
        ]

        def call_value(frame: _Frame) -> Any:
            frame.interpreter.current_line = line or frame.interpreter.current_line
            function = function_expr(frame)
            args: List[Any] = []
            for is_starred, expression in arg_exprs:
                value = expression(frame)
                if is_starred:
                    try:
                        args.extend(list(value))
                    except TypeError as exc:
                        raise InterpretationError("MCS-FLOW-001", f"不可展开: {exc}", frame.line) from exc
                else:
                    args.append(value)
            kwargs: Dict[str, Any] = {}
            for name, expression in kw_exprs:
                value = expression(frame)
                if name is None:
                    if not isinstance(value, Mapping):
                        raise InterpretationError("MCS-FLOW-001", "** 展开需要映射", frame.line)
                    kwargs.update(value)
                else:
                    kwargs[str(name)] = value
            if not callable(function):
                raise InterpretationError("MCS-FLOW-001", f"不可调用: {type(function).__name__}", frame.line)
            frame.interpreter.budget.tick(line)
            result = function(*args, **kwargs)
            return frame.interpreter.await_value(result)

        return call_value
    if op == "bin":
        left = _compile_expr(node.get("left"))
        right = _compile_expr(node.get("right"))
        function = _BINARY_OPERATORS.get(str(node.get("operator")))

        def bin_value(frame: _Frame) -> Any:
            frame.interpreter.current_line = line or frame.interpreter.current_line
            if function is None:
                raise InterpretationError("MCS-FLOW-001", f"不支持的运算符 {node.get('operator')}", line)
            return function(left(frame), right(frame))

        return bin_value
    if op == "bool":
        operator_name = str(node.get("operator"))
        values = [_compile_expr(value) for value in node.get("values") or []]

        def bool_value(frame: _Frame) -> Any:
            frame.interpreter.current_line = line or frame.interpreter.current_line
            result: Any = None
            for expression in values:
                result = expression(frame)
                if operator_name == "And":
                    if not bool(result):
                        return result
                elif operator_name == "Or":
                    if bool(result):
                        return result
                else:
                    raise InterpretationError("MCS-FLOW-001", f"不支持的布尔运算 {operator_name}", line)
            return result

        return bool_value
    if op == "unary":
        operand = _compile_expr(node.get("operand"))
        operator_name = str(node.get("operator"))

        def unary_value(frame: _Frame) -> Any:
            frame.interpreter.current_line = line or frame.interpreter.current_line
            value = operand(frame)
            if operator_name == "Not":
                return not bool(value)
            if operator_name == "USub":
                return -value
            if operator_name == "UAdd":
                return +value
            raise InterpretationError("MCS-FLOW-001", f"不支持的一元运算 {operator_name}", line)

        return unary_value
    if op == "compare":
        left = _compile_expr(node.get("left"))
        comparators = [
            (_COMPARE_OPERATORS.get(str(item.get("operator"))), _compile_expr(item.get("value")))
            for item in node.get("comparators") or []
        ]

        def compare_value(frame: _Frame) -> Any:
            frame.interpreter.current_line = line or frame.interpreter.current_line
            current = left(frame)
            for function, expression in comparators:
                right = expression(frame)
                if function is None:
                    raise InterpretationError("MCS-FLOW-001", "不支持的比较运算", line)
                if not function(current, right):
                    return False
                current = right
            return True

        return compare_value
    if op == "ifexp":
        test = _compile_expr(node.get("test"))
        body = _compile_expr(node.get("body"))
        orelse = _compile_expr(node.get("orelse"))

        def ifexp_value(frame: _Frame) -> Any:
            frame.interpreter.current_line = line or frame.interpreter.current_line
            return body(frame) if bool(test(frame)) else orelse(frame)

        return ifexp_value
    if op in {"list", "tuple", "set"}:
        item_exprs: List[tuple[bool, Callable[[Frame], Any]]] = []
        for item in node.get("items") or []:
            if item.get("op") == "starred":
                item_exprs.append((True, _compile_expr(item.get("value"))))
            else:
                item_exprs.append((False, _compile_expr(item)))
        kind = op

        def collection_value(frame: _Frame) -> Any:
            frame.interpreter.current_line = line or frame.interpreter.current_line
            items: List[Any] = []
            for is_starred, expression in item_exprs:
                value = expression(frame)
                if is_starred:
                    items.extend(value)
                else:
                    items.append(value)
            if kind == "tuple":
                return tuple(items)
            if kind == "set":
                return set(items)
            return items

        return collection_value
    if op == "dict":
        key_exprs = [_compile_expr(key) if key is not None else None for key in node.get("keys") or []]
        value_exprs = [_compile_expr(value) for value in node.get("values") or []]

        def dict_value(frame: _Frame) -> Any:
            frame.interpreter.current_line = line or frame.interpreter.current_line
            result: Dict[Any, Any] = {}
            for key_expr, value_expr in zip(key_exprs, value_exprs):
                if key_expr is None:
                    result.update(value_expr(frame))
                else:
                    result[key_expr(frame)] = value_expr(frame)
            return result

        return dict_value
    if op == "fstring":
        parts = []
        for part in node.get("parts") or []:
            if "text" in part:
                parts.append(("text", str(part.get("text") or ""), None))
            else:
                parts.append(
                    (
                        "value",
                        _compile_expr(part.get("value")),
                        (
                            int(part.get("conversion") or -1),
                            _compile_expr(part.get("format_spec")) if part.get("format_spec") is not None else None,
                        ),
                    )
                )

        def fstring_value(frame: _Frame) -> Any:
            frame.interpreter.current_line = line or frame.interpreter.current_line
            output: List[str] = []
            for kind, value, meta in parts:
                if kind == "text":
                    output.append(value)
                    continue
                resolved = value(frame)
                conversion, format_spec = meta
                if conversion == 114:  # !r
                    resolved = repr(resolved)
                elif conversion == 97:  # !a
                    resolved = ascii(resolved)
                if format_spec is not None:
                    output.append(format(resolved, str(format_spec(frame))))
                else:
                    output.append(str(resolved))
            return "".join(output)

        return fstring_value
    if op == "await":
        value_expr = _compile_expr(node.get("value"))

        def await_value(frame: _Frame) -> Any:
            frame.interpreter.current_line = line or frame.interpreter.current_line
            return frame.interpreter.await_value(value_expr(frame))

        return await_value
    if op == "starred":
        return _compile_expr(node.get("value"))
    if op == "assign_expr":
        target = _compile_target(node.get("target"))
        value_expr = _compile_expr(node.get("value"))

        def assign_expr_value(frame: _Frame) -> Any:
            frame.interpreter.current_line = line or frame.interpreter.current_line
            value = value_expr(frame)
            target(frame, value)
            return value

        return assign_expr_value
    if op == "comprehension":
        return _compile_comprehension(node)
    if op == "lambda":
        params: List[tuple[str, Callable[[Frame], Any], bool]] = []
        for param in node.get("params") or []:
            default_expr = _compile_expr(param.get("default")) if param.get("default") is not None else None
            params.append((str(param.get("name")), default_expr, default_expr is not None))
        body = _compile_expr(node.get("body"))

        def lambda_value(frame: _Frame) -> Any:
            frame.interpreter.current_line = line or frame.interpreter.current_line
            from .interpreter import _MISSING

            evaluated: List[tuple[str, Any]] = []
            for name, default_expr, has_default in params:
                evaluated.append((name, default_expr(frame) if has_default else _MISSING))
            return _CompiledClosure(frame.interpreter, evaluated, body, frame.local, line)

        return lambda_value
    raise InterpretationError("MCS-FLOW-001", f"不支持的表达式 {op}", line)


def _compile_comprehension(node: Mapping[str, Any]) -> Callable[[Frame], Any]:
    line = int(node.get("line") or 0)
    kind = str(node.get("kind") or "list")
    clauses = []
    for clause in node.get("clauses") or []:
        clauses.append(
            (
                _compile_target(clause.get("target")),
                _compile_expr(clause.get("iter")),
                [_compile_expr(condition) for condition in clause.get("ifs") or []],
            )
        )
    key_expr = _compile_expr(node.get("key")) if node.get("key") is not None else None
    value_expr = _compile_expr(node.get("value"))

    def comprehension_value(frame: _Frame) -> Any:
        frame.interpreter.current_line = line or frame.interpreter.current_line
        results: List[Any] = []
        dict_results: Dict[Any, Any] = {}
        scope = Scope({}, parent=frame.local)
        child = _Frame(frame.interpreter, scope)

        def walk(index: int) -> None:
            if index >= len(clauses):
                if kind == "dict":
                    dict_results[key_expr(child)] = value_expr(child)
                else:
                    results.append(value_expr(child))
                return
            target, iterable, ifs = clauses[index]
            values = iterable(child)
            for item in values:
                frame.interpreter.budget.tick(line)
                target(child, item)
                if all(bool(condition(child)) for condition in ifs):
                    walk(index + 1)

        walk(0)
        if kind == "dict":
            return dict_results
        if kind == "set":
            return set(results)
        return results

    return comprehension_value
