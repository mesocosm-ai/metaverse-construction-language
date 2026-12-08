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


class InterpretationError(Exception):
    """A structured runtime failure with a stable error code."""

    def __init__(self, code: str, message: str, line: int = 0) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.line = int(line or 0)


class _ReturnSignal(Exception):
    def __init__(self, value: Any) -> None:
        self.value = value


class _BreakSignal(Exception):
    pass


class _ContinueSignal(Exception):
    pass


class _RaiseSignal(Exception):
    def __init__(self, value: Any) -> None:
        self.value = value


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
    ``exceptions`` holds the exception classes that may be raised/caught.
    """

    def __init__(
        self,
        *,
        globals: Optional[Dict[str, Any]] = None,
        modules: Optional[Dict[str, Any]] = None,
        builtins: Optional[Dict[str, Any]] = None,
        exceptions: Optional[Dict[str, Any]] = None,
        run_awaitable: Optional[Callable[[Any], Any]] = None,
        resolve_service: Optional[Callable[[str], Any]] = None,
    ) -> None:
        self.globals = dict(globals or {})
        self.modules = dict(modules or {})
        self.builtins = dict(builtins or _default_builtins())
        self.exceptions = dict(exceptions or _default_exceptions())
        self.run_awaitable = run_awaitable or (lambda value: value)
        self.resolve_service = resolve_service

    # -- name resolution -------------------------------------------------
    def resolve(self, name: str, local: Optional[Dict[str, Any]] = None) -> Any:
        if local is not None and name in local:
            return local[name]
        if name in self.globals:
            return self.globals[name]
        if name in self.modules:
            return self.modules[name]
        if name in self.exceptions:
            return self.exceptions[name]
        if name in self.builtins:
            return self.builtins[name]
        raise InterpretationError("UNDEFINED_NAME", f"未定义或不可用的名称 {name}")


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
        self.started_at = time_source()
        self.time_source = time_source
        self._last_check = 0
        self.deadline_at = self.started_at + (self.deadline_ms / 1000.0)

    def reset(self) -> None:
        self.steps = 0
        self.depth = 0
        self.started_at = self.time_source()
        self._last_check = 0
        self.deadline_at = self.started_at + (self.deadline_ms / 1000.0)

    def enter_call(self) -> None:
        self.depth += 1
        if self.depth > self.max_depth:
            self.depth -= 1
            raise InterpretationError(
                "CALL_DEPTH_EXCEEDED",
                f"调用深度超过上限 {self.max_depth}",
            )

    def leave_call(self) -> None:
        if self.depth > 0:
            self.depth -= 1

    def tick(self, line: int = 0) -> None:
        self.steps += 1
        if self.steps > self.max_steps:
            raise InterpretationError(
                "EXECUTION_BUDGET_EXCEEDED",
                f"执行预算超过上限 {self.max_steps} 步",
                line,
            )
        if self.steps - self._last_check < 256:
            return
        self._last_check = self.steps
        if self.cancel_event is not None:
            try:
                cancelled = bool(self.cancel_event.is_set())
            except Exception:  # pragma: no cover - defensive
                cancelled = False
            if cancelled:
                raise InterpretationError("EXECUTION_CANCELLED", "执行已取消", line)
        if self.time_source() > self.deadline_at:
            raise InterpretationError(
                "EXECUTION_TIMEOUT",
                f"执行超过 {self.deadline_ms}ms",
                line,
            )


class FlowInterpreter:
    """Execute one flow-IR body against a :class:`Bindings` scope."""

    def __init__(self, bindings: Bindings, budget: Optional[ExecutionBudget] = None) -> None:
        self.bindings = bindings
        self.budget = budget or ExecutionBudget()

    def run(self, ir: Mapping[str, Any], inputs: Optional[Mapping[str, Any]] = None) -> Any:
        body = list((ir or {}).get("body") or [])
        local: Dict[str, Any] = dict(inputs or {})
        try:
            self._execute_block(body, local)
        except _ReturnSignal as signal:
            return signal.value
        return None

    # -- statements ------------------------------------------------------
    def _execute_block(self, block: Iterable[Mapping[str, Any]], local: Dict[str, Any]) -> None:
        for statement in block or []:
            self._execute(statement, local)

    def _execute(self, statement: Mapping[str, Any], local: Dict[str, Any]) -> None:
        self.budget.tick(int(statement.get("line") or 0))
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
            raise _RaiseSignal(self._eval(exc_node, local))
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
        if module_name:
            module = self._require_module(module_name, int(statement.get("line") or 0))
            for alias in names:
                name = str(alias.get("name") or "")
                bound = str(alias.get("as") or name)
                try:
                    local[bound] = getattr(module, name)
                except AttributeError as exc:
                    raise InterpretationError(
                        "CAPABILITY_UNAVAILABLE",
                        f"{module_name} 不提供 {name}",
                        int(statement.get("line") or 0),
                    ) from exc
            return
        for alias in names:
            full = str(alias.get("name") or "")
            root = full.split(".")[0]
            module = self._require_module(full, int(statement.get("line") or 0))
            bound = str(alias.get("as") or root)
            if "." in full:
                resolved: Any = module
                for part in full.split(".")[1:]:
                    resolved = getattr(resolved, part)
                local[bound] = resolved
            else:
                local[bound] = module

    def _require_module(self, module_name: str, line: int) -> Any:
        root = str(module_name or "").split(".")[0]
        module = self.bindings.modules.get(root)
        if module is None:
            raise InterpretationError(
                "CAPABILITY_UNAVAILABLE",
                f"不可用的能力模块 {module_name}",
                line,
            )
        return module

    def _assign(self, target: Mapping[str, Any], value: Any, local: Dict[str, Any]) -> None:
        op = (target or {}).get("op")
        if op == "name_target":
            local[str(target.get("id"))] = value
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
            try:
                values = list(value)
            except TypeError as exc:
                raise InterpretationError("MCS-FLOW-001", f"无法解包赋值: {exc}") from exc
            if len(values) != len(items):
                raise InterpretationError(
                    "MCS-FLOW-001",
                    f"解包数量不匹配: 期望 {len(items)}，实际 {len(values)}",
                )
            for item, item_value in zip(items, values):
                self._assign(item, item_value, local)
            return
        raise InterpretationError("MCS-FLOW-001", f"不支持的赋值目标 {op}")

    def _delete_target(self, target: Mapping[str, Any], local: Dict[str, Any]) -> None:
        op = (target or {}).get("op")
        if op == "name_target":
            local.pop(str(target.get("id")), None)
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
            if name in local:
                return local[name]
            try:
                return self.bindings.resolve(name)
            except InterpretationError:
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
        if op == "const":
            return node.get("value")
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
        scope = dict(local)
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
