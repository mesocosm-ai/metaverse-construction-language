"""Interpreter for the structured MCL/MCS flow IR.

The interpreter is deliberately small and closed: it only understands the
instruction set produced by :mod:`mcl_sdk.domain.parser.flow_ir`, resolves names
from an explicit scope, and calls host callables through one gateway.  It never
calls ``exec``/``eval`` on source text and has no access to builtins that are
not in :data:`mcl_sdk.domain.parser.flow_ir.ALLOWED_BUILTINS`.

Every method body gets its own local scope.  Nested calls (``self.call(...)``,
``self.<page_method>(...)``, ``mcs.<service_method>(...)``) go through the host
gateway, which owns the call-depth counter and the shared execution budget, so
an interpreter frame cannot recurse around the limits.
"""

from __future__ import annotations

import builtins as _builtins
import inspect
import operator
import time
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional

from ...domain.parser.flow_ir import ALLOWED_BUILTINS, ALLOWED_EXCEPTIONS, FLOW_IR_VERSION

_MISSING = object()


class InterpretationError(Exception):
    """A structured runtime failure with a stable error code."""

    def __init__(self, code: str, message: str, line: int = 0) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.line = int(line or 0)
        # Filled in by the interpreter/executor boundary: method frames from
        # innermost to outermost, each ``{namespace, method, line, op}``.
        self.frames: List[Dict[str, Any]] = []


class ExecutionControlError(BaseException):
    """Budget/timeout/cancel/depth failures that user code cannot catch.

    ``compat``-era methods wrap host calls in ``except Exception`` blocks; a
    plain ``InterpretationError`` would let those blocks swallow the execution
    budget.  Control failures derive from ``BaseException`` so only the runtime
    boundary handles them, while ``except Exception`` in a Space still works for
    ordinary errors.
    """

    def __init__(self, code: str, message: str, line: int = 0) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.line = int(line or 0)
        self.frames: List[Dict[str, Any]] = []


class _ReturnSignal(Exception):
    def __init__(self, value: Any) -> None:
        self.value = value


class _BreakSignal(Exception):
    pass


class _ContinueSignal(Exception):
    pass


class _RaiseSignal(Exception):
    def __init__(self, value: Any, cause: Any = None) -> None:
        self.value = value
        self.cause = cause


class Scope:
    """A lambda/comprehension scope layered over its defining scope.

    The defining scope is kept by reference, so a closure observes later
    mutations exactly like CPython's cell variables.
    """

    __slots__ = ("values", "parent")

    def __init__(self, values: Optional[Dict[str, Any]] = None, parent: Any = None) -> None:
        self.values: Dict[str, Any] = dict(values or {})
        self.parent = parent

    def lookup(self, name: str) -> tuple[bool, Any]:
        if name in self.values:
            return True, self.values[name]
        parent = self.parent
        if isinstance(parent, Scope):
            return parent.lookup(name)
        if isinstance(parent, Mapping):
            if name in parent:
                return True, parent[name]
        return False, None

    def __contains__(self, name: str) -> bool:
        found, _ = self.lookup(name)
        return found

    def set(self, name: str, value: Any) -> None:
        self.values[name] = value

    def pop(self, name: str) -> None:
        self.values.pop(name, None)


class _Closure:
    """A compiled ``lambda`` value executed by the interpreting runtime."""

    __slots__ = ("interpreter", "params", "body", "defining_scope", "line")

    def __init__(
        self,
        interpreter: "FlowInterpreter",
        params: List[tuple[str, Any]],
        body: Any,
        defining_scope: Any,
        line: int = 0,
    ) -> None:
        self.interpreter = interpreter
        self.params = list(params)
        self.body = body
        self.defining_scope = defining_scope
        self.line = int(line or 0)

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        values: Dict[str, Any] = {}
        params = self.params
        if len(args) > len(params):
            raise TypeError(
                f"lambda 期望最多 {len(params)} 个位置参数，实际 {len(args)} 个"
            )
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
        return self.interpreter._eval(self.body, scope)


_BINARY_OPERATORS: Dict[str, Callable[[Any, Any], Any]] = {
    "Add": operator.add,
    "Sub": operator.sub,
    "Mult": operator.mul,
    "Div": operator.truediv,
    "FloorDiv": operator.floordiv,
    "Mod": operator.mod,
    "Pow": operator.pow,
    "BitOr": operator.or_,
    "BitAnd": operator.and_,
}

_COMPARE_OPERATORS: Dict[str, Callable[[Any, Any], Any]] = {
    "Eq": operator.eq,
    "NotEq": operator.ne,
    "Lt": operator.lt,
    "LtE": operator.le,
    "Gt": operator.gt,
    "GtE": operator.ge,
    "Is": operator.is_,
    "IsNot": operator.is_not,
    "In": lambda left, right: left in right,
    "NotIn": lambda left, right: left not in right,
}


def _is_awaitable(value: Any) -> bool:
    return inspect.isawaitable(value)


class Bindings:
    """Everything a method scope can name.

    ``globals`` holds the runtime-provided objects (``self``, ``db``, ``ctx``,
    ``mcs``); ``modules`` holds the whitelisted capability namespaces;
    ``exceptions`` holds the exception classes that may be raised/caught;
    ``capabilities`` holds the host capability ports (``http``, ``files``, ...).
    """

    def __init__(
        self,
        *,
        globals: Optional[Dict[str, Any]] = None,
        modules: Optional[Dict[str, Any]] = None,
        builtins: Optional[Dict[str, Any]] = None,
        exceptions: Optional[Dict[str, Any]] = None,
        capabilities: Optional[Dict[str, Any]] = None,
        extra_builtins: Optional[Dict[str, Any]] = None,
        extra_exceptions: Optional[Dict[str, Any]] = None,
        run_awaitable: Optional[Callable[[Any], Any]] = None,
        resolve_service: Optional[Callable[[str], Any]] = None,
    ) -> None:
        self.globals = dict(globals or {})
        self.modules = dict(modules or {})
        self.builtins = dict(builtins or _default_builtins())
        if extra_builtins:
            self.builtins.update(extra_builtins)
        self.exceptions = dict(exceptions or _default_exceptions())
        if extra_exceptions:
            self.exceptions.update(extra_exceptions)
        self.capabilities = dict(capabilities or {})
        self.run_awaitable = run_awaitable or (lambda value: value)
        self.resolve_service = resolve_service

    # -- name resolution -------------------------------------------------
    def resolve(self, name: str, local: Optional[Any] = None) -> Any:
        if local is not None:
            if isinstance(local, Scope):
                found, value = local.lookup(name)
                if found:
                    return value
            elif name in local:
                return local[name]
        if name in self.globals:
            return self.globals[name]
        if name in self.modules:
            return self.modules[name]
        if name in self.capabilities:
            return self.capabilities[name]
        if name in self.exceptions:
            return self.exceptions[name]
        if name in self.builtins:
            return self.builtins[name]
        raise InterpretationError("UNDEFINED_NAME", f"未定义或不可用的名称 {name}")

    # -- module resolution ----------------------------------------------
    def resolve_module(self, module_name: str) -> Any:
        """Resolve a dotted import path from the bound façade roots.

        Never touches ``sys.modules``: the only modules reachable here are the
        whitelisted namespaces the runtime put in ``modules``.
        """

        parts = [part for part in str(module_name or "").split(".") if part]
        if not parts:
            raise InterpretationError("CAPABILITY_UNAVAILABLE", "未声明能力模块")
        module = self.modules.get(parts[0])
        if module is None:
            raise InterpretationError(
                "CAPABILITY_UNAVAILABLE",
                f"不可用的能力模块 {module_name}",
            )
        for part in parts[1:]:
            try:
                module = getattr(module, part)
            except AttributeError as exc:
                raise InterpretationError(
                    "CAPABILITY_UNAVAILABLE",
                    f"{'.'.join(parts)} 不是可用的能力模块路径",
                ) from exc
        return module


def _default_builtins() -> Dict[str, Any]:
    table: Dict[str, Any] = {}
    for name in ALLOWED_BUILTINS:
        value = getattr(_builtins, name, None)
        if value is not None:
            table[name] = value
    return table


def _default_exceptions() -> Dict[str, Any]:
    table: Dict[str, Any] = {}
    for name in ALLOWED_EXCEPTIONS:
        value = getattr(_builtins, name, None)
        if value is not None:
            table[name] = value
    return table


class ExecutionBudget:
    """Shared call/step/time budget for one outermost invocation."""

    def __init__(
        self,
        *,
        max_steps: int = 200_000,
        max_depth: int = 32,
        deadline_ms: int = 30_000,
        cancel_event: Any = None,
        time_source: Callable[[], float] = time.monotonic,
    ) -> None:
        self.max_steps = max(1, int(max_steps))
        self.max_depth = max(1, int(max_depth))
        self.deadline_ms = max(1, int(deadline_ms))
        self.cancel_event = cancel_event
        self.steps = 0
        self.depth = 0
        self.io_calls = 0
        self.started_at = time_source()
        self.time_source = time_source
        self._last_check = 0
        self.deadline_at = self.started_at + (self.deadline_ms / 1000.0)

    def reset(self) -> None:
        self.steps = 0
        self.depth = 0
        self.io_calls = 0
        self.started_at = self.time_source()
        self._last_check = 0
        self.deadline_at = self.started_at + (self.deadline_ms / 1000.0)

    def remaining_ms(self) -> int:
        return max(0, int((self.deadline_at - self.time_source()) * 1000.0))

    def _cancelled(self) -> bool:
        if self.cancel_event is None:
            return False
        try:
            return bool(self.cancel_event.is_set())
        except Exception:  # pragma: no cover - defensive
            return False

    def note_io(self) -> None:
        """Account for one capability call and enforce cancel/deadline now.

        Wall-clock and cancellation are checked on every port call, not only
        every 256 interpreter steps, because a single blocked port call can
        consume the whole budget.
        """

        self.io_calls += 1
        if self._cancelled():
            raise ExecutionControlError("EXECUTION_CANCELLED", "执行已取消")
        if self.time_source() > self.deadline_at:
            raise ExecutionControlError(
                "EXECUTION_TIMEOUT",
                f"执行超过 {self.deadline_ms}ms",
            )

    def enter_call(self) -> None:
        self.depth += 1
        if self.depth > self.max_depth:
            self.depth -= 1
            raise ExecutionControlError(
                "CALL_DEPTH_EXCEEDED",
                f"调用深度超过上限 {self.max_depth}",
            )

    def leave_call(self) -> None:
        if self.depth > 0:
            self.depth -= 1

    def tick(self, line: int = 0) -> None:
        self.steps += 1
        if self.steps > self.max_steps:
            raise ExecutionControlError(
                "EXECUTION_BUDGET_EXCEEDED",
                f"执行预算超过上限 {self.max_steps} 步",
                line,
            )
        if self.steps - self._last_check < 256:
            return
        self._last_check = self.steps
        if self._cancelled():
            raise ExecutionControlError("EXECUTION_CANCELLED", "执行已取消", line)
        if self.time_source() > self.deadline_at:
            raise ExecutionControlError(
                "EXECUTION_TIMEOUT",
                f"执行超过 {self.deadline_ms}ms",
                line,
            )


class FlowInterpreter:
    """Execute one flow-IR body against a :class:`Bindings` scope."""

    def __init__(
        self,
        bindings: Bindings,
        budget: Optional[ExecutionBudget] = None,
        *,
        method_name: str = "",
        namespace: str = "",
    ) -> None:
        self.bindings = bindings
        self.budget = budget or ExecutionBudget()
        self.method_name = str(method_name or "")
        self.namespace = str(namespace or "")
        self.current_line = 0
        self.current_op = ""

    def run(self, ir: Mapping[str, Any], inputs: Optional[Mapping[str, Any]] = None) -> Any:
        body = list((ir or {}).get("body") or [])
        local: Dict[str, Any] = dict(inputs or {})
        try:
            self._execute_block(body, local)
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
        frames = getattr(error, "frames", None)
        if frames is None:
            frames = []
        if not frames or frames[0] != frame:
            error.frames = [frame] + list(frames)

    # -- statements ------------------------------------------------------
    def _execute_block(self, block: Iterable[Mapping[str, Any]], local: Dict[str, Any]) -> None:
        for statement in block or []:
            self._execute(statement, local)

    def _execute(self, statement: Mapping[str, Any], local: Dict[str, Any]) -> None:
        line = int(statement.get("line") or 0)
        self.current_line = line
        self.current_op = str(statement.get("op") or "")
        self.budget.tick(line)
        op = statement.get("op")
        if op == "assign":
            value = self._eval(statement.get("value"), local)
            for target in statement.get("targets") or []:
                self._assign(target, value, local)
            return
        if op == "augassign":
            target = statement.get("target")
            current = self._read_target(target, local)
            right = self._eval(statement.get("value"), local)
            function = _BINARY_OPERATORS.get(str(statement.get("operator")))
            if function is None:
                raise InterpretationError(
                    "MCS-FLOW-001",
                    f"不支持的自增运算符 {statement.get('operator')}",
                    int(statement.get("line") or 0),
                )
            self._assign(target, function(current, right), local)
            return
        if op == "if":
            branch = statement.get("body") if self._truthy(self._eval(statement.get("test"), local)) else statement.get("orelse")
            self._execute_block(branch or [], local)
            return
        if op == "for":
            iterable = self._eval(statement.get("iter"), local)
            try:
                for item in iterable:
                    self.budget.tick(int(statement.get("line") or 0))
                    self._assign(statement.get("target"), item, local)
                    try:
                        self._execute_block(statement.get("body") or [], local)
                    except _ContinueSignal:
                        continue
                    except _BreakSignal:
                        break
            except TypeError as exc:
                raise InterpretationError("MCS-FLOW-001", f"不可迭代: {exc}", int(statement.get("line") or 0))
            return
        if op == "while":
            while self._truthy(self._eval(statement.get("test"), local)):
                self.budget.tick(int(statement.get("line") or 0))
                try:
                    self._execute_block(statement.get("body") or [], local)
                except _ContinueSignal:
                    continue
                except _BreakSignal:
                    break
            return
        if op == "break":
            raise _BreakSignal()
        if op == "continue":
            raise _ContinueSignal()
        if op == "return":
            value = self._eval(statement.get("value"), local) if statement.get("value") is not None else None
            raise _ReturnSignal(value)
        if op == "raise":
            exc_node = statement.get("exc")
            if exc_node is None:
                raise _RaiseSignal(Exception())
            cause = self._eval(statement.get("cause"), local) if statement.get("cause") is not None else None
            value = self._eval(exc_node, local)
            if cause is not None:
                try:
                    value.__cause__ = cause
                except Exception:  # pragma: no cover - defensive
                    pass
            raise _RaiseSignal(value, cause)
        if op == "with":
            self._execute_with(statement, local)
            return
        if op == "try":
            self._execute_try(statement, local)
            return
        if op == "import":
            self._execute_import(statement, local)
            return
        if op == "expr":
            self._eval(statement.get("value"), local)
            return
        if op == "delete":
            for target in statement.get("targets") or []:
                self._delete_target(target, local)
            return
        if op == "pass":
            return
        raise InterpretationError(
            "MCS-FLOW-001",
            f"不支持的指令 {op}",
            int(statement.get("line") or 0),
        )

    def _execute_try(self, statement: Mapping[str, Any], local: Dict[str, Any]) -> None:
        handled = False
        try:
            self._execute_block(statement.get("body") or [], local)
        except (_ReturnSignal, _BreakSignal, _ContinueSignal):
            raise
        except Exception as exc:  # noqa: BLE001 - user-level try/except
            error = exc.value if isinstance(exc, _RaiseSignal) else exc
            for handler in statement.get("handlers") or []:
                if self._matches_handler(handler, error, local):
                    if handler.get("name"):
                        local[str(handler["name"])] = error
                    self._execute_block(handler.get("body") or [], local)
                    handled = True
                    break
            if not handled:
                raise
        else:
            self._execute_block(statement.get("orelse") or [], local)
        finally:
            self._execute_block(statement.get("finalbody") or [], local)

    def _execute_with(self, statement: Mapping[str, Any], local: Dict[str, Any]) -> None:
        items = list(statement.get("items") or [])

        def run(index: int) -> None:
            if index >= len(items):
                self._execute_block(statement.get("body") or [], local)
                return
            item = items[index]
            manager = self._eval(item.get("context"), local)
            enter = getattr(manager, "__enter__", None)
            if not callable(enter):
                raise InterpretationError(
                    "MCS-FLOW-001",
                    f"with 上下文不可用: {type(manager).__name__} 没有 __enter__",
                    int(item.get("line") or statement.get("line") or 0),
                )
            value = enter()
            if item.get("optional_vars") is not None:
                self._assign(item.get("optional_vars"), value, local)
            try:
                run(index + 1)
            except (ExecutionControlError, _ReturnSignal, _BreakSignal, _ContinueSignal):
                self._exit_context(manager, None, None, None)
                raise
            except BaseException as exc:
                error_value = exc.value if isinstance(exc, _RaiseSignal) else exc
                if self._exit_context(manager, type(error_value), error_value, getattr(error_value, "__traceback__", None)):
                    return
                raise
            else:
                self._exit_context(manager, None, None, None)

        run(0)

    @staticmethod
    def _exit_context(manager: Any, exc_type: Any, exc: Any, tb: Any) -> bool:
        exit_method = getattr(manager, "__exit__", None)
        if not callable(exit_method):
            return False
        try:
            return bool(exit_method(exc_type, exc, tb))
        except (ExecutionControlError, _ReturnSignal, _BreakSignal, _ContinueSignal):
            raise
        except BaseException:
            # A failing __exit__ must not mask the original user exception.
            return False

    def _matches_handler(self, handler: Mapping[str, Any], error: Any, local: Dict[str, Any]) -> bool:
        type_node = handler.get("type")
        if type_node is None:
            return True
        expected = self._eval(type_node, local)
        try:
            return isinstance(error, expected)
        except TypeError:
            return False

    def _execute_import(self, statement: Mapping[str, Any], local: Dict[str, Any]) -> None:
        module_name = str(statement.get("module") or "")
        names = list(statement.get("names") or [])
        line = int(statement.get("line") or 0)
        if module_name:
            module = self.bindings.resolve_module(module_name)
            for alias in names:
                name = str(alias.get("name") or "")
                bound = str(alias.get("as") or name)
                try:
                    local[bound] = getattr(module, name)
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
            # ``import a.b`` binds the root package; ``import a.b as c`` and
            # ``from a.b import c`` resolve the dotted module itself.
            if "." in full and alias.get("as"):
                local[bound] = self.bindings.resolve_module(full)
            else:
                local[bound] = self.bindings.resolve_module(root)

    def _require_module(self, module_name: str, line: int) -> Any:
        return self.bindings.resolve_module(module_name)

    def _assign(self, target: Mapping[str, Any], value: Any, local: Dict[str, Any]) -> None:
        op = (target or {}).get("op")
        if op == "name_target":
            name = str(target.get("id"))
            if isinstance(local, Scope):
                local.set(name, value)
            else:
                local[name] = value
            return
        if op == "attr_target":
            owner = self._eval(target.get("value"), local)
            self._set_attribute(owner, str(target.get("name")), value)
            return
        if op == "index_target":
            owner = self._eval(target.get("value"), local)
            index = self._eval(target.get("index"), local)
            try:
                owner[index] = value
            except Exception as exc:  # noqa: BLE001
                raise InterpretationError("MCS-FLOW-001", f"不可赋值的下标: {exc}") from exc
            return
        if op == "tuple_target":
            items = list(target.get("items") or [])
            star_index = int(target.get("star_index") or -1)
            try:
                values = list(value)
            except TypeError as exc:
                raise InterpretationError("MCS-FLOW-001", f"无法解包赋值: {exc}") from exc
            if star_index < 0:
                if len(values) != len(items):
                    raise InterpretationError(
                        "MCS-FLOW-001",
                        f"解包数量不匹配: 期望 {len(items)}，实际 {len(values)}",
                    )
                for item, item_value in zip(items, values):
                    self._assign(item, item_value, local)
                return
            tail = len(items) - star_index - 1
            if len(values) < star_index + tail:
                raise InterpretationError(
                    "MCS-FLOW-001",
                    f"解包数量不足: 至少 {star_index + tail}，实际 {len(values)}",
                )
            for index in range(star_index):
                self._assign(items[index], values[index], local)
            self._assign(items[star_index], values[star_index:len(values) - tail], local)
            for offset in range(tail):
                self._assign(items[star_index + 1 + offset], values[len(values) - tail + offset], local)
            return
        raise InterpretationError("MCS-FLOW-001", f"不支持的赋值目标 {op}")

    def _delete_target(self, target: Mapping[str, Any], local: Dict[str, Any]) -> None:
        op = (target or {}).get("op")
        if op == "name_target":
            name = str(target.get("id"))
            if isinstance(local, Scope):
                local.pop(name)
            else:
                local.pop(name, None)
            return
        if op == "attr_target":
            owner = self._eval(target.get("value"), local)
            name = str(target.get("name"))
            if not name or name.startswith("__"):
                raise InterpretationError("ATTRIBUTE_FORBIDDEN", f"禁止访问属性 {name}")
            try:
                delattr(owner, name)
            except AttributeError as exc:
                raise InterpretationError("ATTRIBUTE_NOT_FOUND", str(exc)) from exc
            return
        if op == "index_target":
            owner = self._eval(target.get("value"), local)
            index = self._eval(target.get("index"), local)
            try:
                del owner[index]
            except Exception as exc:  # noqa: BLE001
                raise InterpretationError("MCS-FLOW-001", f"不可删除的下标: {exc}") from exc
            return
        raise InterpretationError("MCS-FLOW-001", f"不支持的删除目标 {op}")

    def _read_target(self, target: Mapping[str, Any], local: Dict[str, Any]) -> Any:
        op = (target or {}).get("op")
        if op == "name_target":
            name = str(target.get("id"))
            try:
                return self.bindings.resolve(name, local)
            except InterpretationError:
                if isinstance(local, Scope):
                    local.set(name, None)
                else:
                    local[name] = None
                return None
        if op == "attr_target":
            return self._get_attribute(self._eval(target.get("value"), local), str(target.get("name")))
        if op == "index_target":
            return self._eval(target.get("value"), local)[self._eval(target.get("index"), local)]
        raise InterpretationError("MCS-FLOW-001", f"不支持的自增目标 {op}")

    # -- expressions -----------------------------------------------------
    def _eval(self, node: Optional[Mapping[str, Any]], local: Dict[str, Any]) -> Any:
        if node is None:
            return None
        line = int(node.get("line") or 0)
        op = node.get("op")
        if line:
            self.current_line = line
        self.current_op = str(op or self.current_op)
        if op == "const":
            return node.get("value")
        if op == "bytes":
            return bytes.fromhex(str(node.get("hex") or ""))
        if op == "lambda":
            params: List[tuple[str, Any]] = []
            for param in node.get("params") or []:
                default = _MISSING
                if param.get("default") is not None:
                    default = self._eval(param.get("default"), local)
                params.append((str(param.get("name")), default))
            closure = _Closure(self, params, node.get("body"), local, line)
            return closure
        if op == "name":
            try:
                return self.bindings.resolve(str(node.get("id")), local)
            except InterpretationError as exc:
                raise InterpretationError(exc.code, exc.message, line) from exc
        if op == "attr":
            owner = self._eval(node.get("value"), local)
            return self._get_attribute(owner, str(node.get("name")), line)
        if op == "subscript":
            owner = self._eval(node.get("value"), local)
            index = self._eval(node.get("index"), local)
            # Operand errors stay native so user-level try/except can handle
            # them exactly like the legacy executor did.
            return owner[index]
        if op == "slice":
            lower = self._eval(node.get("lower"), local) if node.get("lower") is not None else None
            upper = self._eval(node.get("upper"), local) if node.get("upper") is not None else None
            step = self._eval(node.get("step"), local) if node.get("step") is not None else None
            return slice(lower, upper, step)
        if op == "call":
            return self._eval_call(node, local)
        if op == "bin":
            function = _BINARY_OPERATORS.get(str(node.get("operator")))
            left = self._eval(node.get("left"), local)
            right = self._eval(node.get("right"), local)
            if function is None:
                raise InterpretationError("MCS-FLOW-001", f"不支持的运算符 {node.get('operator')}", line)
            return function(left, right)
        if op == "bool":
            operator_name = str(node.get("operator"))
            for value_node in node.get("values") or []:
                value = self._eval(value_node, local)
                if operator_name == "And":
                    if not self._truthy(value):
                        return value
                elif operator_name == "Or":
                    if self._truthy(value):
                        return value
                else:
                    raise InterpretationError("MCS-FLOW-001", f"不支持的布尔运算 {operator_name}", line)
            return value
        if op == "unary":
            operand = self._eval(node.get("operand"), local)
            operator_name = str(node.get("operator"))
            if operator_name == "Not":
                return not self._truthy(operand)
            if operator_name == "USub":
                return -operand
            if operator_name == "UAdd":
                return +operand
            raise InterpretationError("MCS-FLOW-001", f"不支持的一元运算 {operator_name}", line)
        if op == "compare":
            left = self._eval(node.get("left"), local)
            for comparator in node.get("comparators") or []:
                function = _COMPARE_OPERATORS.get(str(comparator.get("operator")))
                right = self._eval(comparator.get("value"), local)
                if function is None:
                    raise InterpretationError("MCS-FLOW-001", f"不支持的比较 {comparator.get('operator')}", line)
                left_result = function(left, right)
                if not left_result:
                    return False
                left = right
            return True
        if op == "ifexp":
            return self._eval(node.get("body"), local) if self._truthy(self._eval(node.get("test"), local)) else self._eval(node.get("orelse"), local)
        if op in {"list", "tuple", "set"}:
            items: List[Any] = []
            for item_node in node.get("items") or []:
                if item_node.get("op") == "starred":
                    items.extend(self._eval(item_node.get("value"), local))
                else:
                    items.append(self._eval(item_node, local))
            if op == "tuple":
                return tuple(items)
            if op == "set":
                return set(items)
            return items
        if op == "dict":
            result: Dict[Any, Any] = {}
            keys = list(node.get("keys") or [])
            values = list(node.get("values") or [])
            for key_node, value_node in zip(keys, values):
                if key_node is None:
                    result.update(self._eval(value_node, local))
                    continue
                result[self._eval(key_node, local)] = self._eval(value_node, local)
            return result
        if op == "fstring":
            parts: List[str] = []
            for part in node.get("parts") or []:
                if "text" in part:
                    parts.append(str(part.get("text") or ""))
                    continue
                value = self._eval(part.get("value"), local)
                conversion = int(part.get("conversion") or -1)
                if conversion == 114:  # !r
                    value = repr(value)
                elif conversion == 97:  # !a
                    value = ascii(value)
                spec_node = part.get("format_spec")
                if spec_node is not None:
                    spec = self._eval(spec_node, local)
                    parts.append(format(value, str(spec)))
                else:
                    parts.append(str(value))
            return "".join(parts)
        if op == "await":
            value = self._eval(node.get("value"), local)
            if _is_awaitable(value):
                return self.bindings.run_awaitable(value)
            return value
        if op == "starred":
            return self._eval(node.get("value"), local)
        if op == "assign_expr":
            value = self._eval(node.get("value"), local)
            self._assign(node.get("target"), value, local)
            return value
        if op == "comprehension":
            return self._eval_comprehension(node, local)
        raise InterpretationError("MCS-FLOW-001", f"不支持的表达式 {op}", line)

    def _eval_call(self, node: Mapping[str, Any], local: Dict[str, Any]) -> Any:
        line = int(node.get("line") or 0)
        function = self._eval(node.get("func"), local)
        args: List[Any] = []
        for argument in node.get("args") or []:
            if argument.get("op") == "starred":
                args.extend(self._eval_sequence(argument.get("value"), local, line))
            else:
                args.append(self._eval(argument, local))
        kwargs: Dict[str, Any] = {}
        for keyword in node.get("kwargs") or []:
            name = keyword.get("name")
            value = self._eval(keyword.get("value"), local)
            if name is None:
                if not isinstance(value, Mapping):
                    raise InterpretationError("MCS-FLOW-001", "** 展开需要映射", line)
                kwargs.update(value)
            else:
                kwargs[str(name)] = value
        if not callable(function):
            raise InterpretationError("MCS-FLOW-001", f"不可调用: {type(function).__name__}", line)
        self.budget.tick(line)
        # Host/runtime errors (db conflicts, agent failures) stay Python
        # exceptions so user-level try/except can handle them.
        result = function(*args, **kwargs)
        if _is_awaitable(result):
            return self.bindings.run_awaitable(result)
        return result

    def _eval_sequence(self, node: Optional[Mapping[str, Any]], local: Dict[str, Any], line: int) -> List[Any]:
        value = self._eval(node, local)
        try:
            return list(value)
        except TypeError as exc:
            raise InterpretationError("MCS-FLOW-001", f"不可展开: {exc}", line) from exc

    def _eval_comprehension(self, node: Mapping[str, Any], local: Dict[str, Any]) -> Any:
        line = int(node.get("line") or 0)
        kind = str(node.get("kind") or "list")
        results: List[Any] = []
        dict_results: Dict[Any, Any] = {}
        scope = Scope({}, parent=local)
        clauses = list(node.get("clauses") or [])

        def walk(index: int) -> None:
            if index >= len(clauses):
                if kind == "dict":
                    dict_results[self._eval(node.get("key"), scope)] = self._eval(node.get("value"), scope)
                else:
                    results.append(self._eval(node.get("value"), scope))
                return
            clause = clauses[index]
            iterable = self._eval(clause.get("iter"), scope)
            for item in iterable:
                self.budget.tick(line)
                self._assign(clause.get("target"), item, scope)
                if all(self._truthy(self._eval(condition, scope)) for condition in clause.get("ifs") or []):
                    walk(index + 1)

        walk(0)
        if kind == "dict":
            return dict_results
        if kind == "set":
            return set(results)
        if kind == "generator":
            return results
        return results

    # -- helpers ---------------------------------------------------------
    @staticmethod
    def _truthy(value: Any) -> bool:
        return bool(value)

    def _get_attribute(self, owner: Any, name: str, line: int = 0) -> Any:
        if not name or name.startswith("__"):
            raise InterpretationError("ATTRIBUTE_FORBIDDEN", f"禁止访问属性 {name}", line)
        try:
            return getattr(owner, name)
        except AttributeError:
            if isinstance(owner, Mapping) and name in owner:
                return owner[name]
            raise InterpretationError(
                "ATTRIBUTE_NOT_FOUND",
                f"{type(owner).__name__} 没有属性 {name}",
                line,
            )

    def _set_attribute(self, owner: Any, name: str, value: Any) -> None:
        if not name or name.startswith("__"):
            raise InterpretationError("ATTRIBUTE_FORBIDDEN", f"禁止访问属性 {name}")
        try:
            setattr(owner, name, value)
        except AttributeError as exc:
            raise InterpretationError("ATTRIBUTE_NOT_FOUND", str(exc)) from exc
