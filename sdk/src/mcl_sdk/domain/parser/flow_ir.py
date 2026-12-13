"""Structured execution IR for MCL/MCS method bodies.

The runtime used to hand every method body to Python's ``exec``.  This module
turns the already-normalized flow code (``analyze_skill_flow`` unparses it into
canonical Python) into a closed, JSON-serializable instruction tree so a method
can be validated at compile time and executed by a small interpreter instead of
the host interpreter.

Design rules:

* The instruction set is closed.  An ``ast`` node outside the set becomes an
  ``MCS-FLOW-001`` reason instead of silently falling back to ``exec``.
* Names are resolved statically.  Every ``Name`` load must come from a declared
  input, an assignment, a loop target, an exception alias or a whitelisted
  builtin; imports are restricted to pure standard-library modules.  Anything
  else is an ``MCS-FLOW-002`` reason.
* Dunder attribute access is rejected (``MCS-FLOW-003``); the interpreter never
  walks ``__class__`` / ``__globals__`` chains.
* The IR carries source line numbers so diagnostics point at the flow line, not
  at the wrapper.
"""

from __future__ import annotations

import ast
from typing import Any, Dict, List, Optional, Tuple

FLOW_IR_VERSION = 2

#: Pure standard-library modules the interpreter may expose as read-only
#: capability namespaces.  They cannot reach the filesystem, the network or the
#: host process.
ALLOWED_IMPORT_MODULES = frozenset({"uuid", "json", "datetime", "math", "re"})

#: Standard-library shapes the compatibility lowering pass may map onto host
#: capability ports.  These names are *only* admitted when
#: ``compile_flow(..., compat_imports=True)``; the interpreter never binds the
#: real modules for them.  Without the switch they stay ``MCS-FLOW-002`` gaps.
LOWERED_IMPORT_MODULES = frozenset(
    {"urllib", "os", "zipfile", "csv", "io", "html", "zlib", "xml"}
)

#: Capability ports a lowered import (or a bare capability name) requires.
IMPORT_CAPABILITIES: Dict[str, Tuple[str, ...]] = {
    "urllib": ("http", "urls"),
    "os": ("files",),
    "zipfile": ("files", "documents"),
    "xml": ("documents",),
    "zlib": ("documents",),
}

#: Host capability names usable from a structured method.  They resolve from
#: :class:`mcl_sdk.application.runtime.interpreter.Bindings`; an unconfigured
#: port fails with ``CAPABILITY_UNAVAILABLE`` at invoke time.
CAPABILITY_NAMES = frozenset(
    {"http", "urls", "files", "documents", "env", "tasks"}
)

#: Builtins the interpreter provides.  Anything else is a capability gap.
ALLOWED_BUILTINS = frozenset(
    {
        "abs",
        "all",
        "any",
        "bool",
        "chr",
        "dict",
        "divmod",
        "enumerate",
        "float",
        "format",
        "int",
        "isinstance",
        "len",
        "list",
        "max",
        "min",
        "ord",
        "pow",
        "range",
        "reversed",
        "round",
        "set",
        "sorted",
        "str",
        "sum",
        "tuple",
        "zip",
    }
)

#: Builtins that are only admitted when a capability port backs them.  ``open``
#: is bound to the files port; it is never Python's real ``open``.
CAPABILITY_BUILTINS: Dict[str, str] = {"open": "files"}

#: Exception classes that may appear in ``except`` / ``raise``.
ALLOWED_EXCEPTIONS = frozenset(
    {
        "Exception",
        "ValueError",
        "TypeError",
        "KeyError",
        "IndexError",
        "RuntimeError",
        "ZeroDivisionError",
        "AttributeError",
        "OSError",
        "IOError",
        "FileNotFoundError",
        "CapabilityError",
    }
)

STMT_OP_CONTRACT: Dict[str, Tuple[str, ...]] = {
    "assign": ("targets", "value"),
    "augassign": ("target", "operator", "value"),
    "if": ("test", "body", "orelse"),
    "for": ("target", "iter", "body", "orelse"),
    "while": ("test", "body", "orelse"),
    "break": (),
    "continue": (),
    "return": ("value",),
    "raise": ("exc", "cause"),
    "try": ("body", "handlers", "orelse", "finalbody"),
    "import": ("module", "names", "level"),
    "expr": ("value",),
    "pass": (),
    "delete": ("targets",),
    "with": ("items", "body"),
}

EXPR_OP_CONTRACT: Dict[str, Tuple[str, ...]] = {
    "const": ("value",),
    "bytes": ("hex",),
    "name": ("id",),
    "attr": ("value", "name"),
    "subscript": ("value", "index"),
    "slice": ("lower", "upper", "step"),
    "call": ("func", "args", "kwargs"),
    "bin": ("operator", "left", "right"),
    "bool": ("operator", "values"),
    "unary": ("operator", "operand"),
    "compare": ("left", "comparators"),
    "ifexp": ("test", "body", "orelse"),
    "list": ("items",),
    "tuple": ("items",),
    "set": ("items",),
    "dict": ("keys", "values"),
    "fstring": ("parts",),
    "await": ("value",),
    "starred": ("value",),
    "comprehension": ("kind", "key", "value", "clauses"),
    "lambda": ("params", "body"),
}


class FlowUnsupported(Exception):
    """One construct the structured runtime cannot represent."""

    def __init__(self, code: str, message: str, line: int = 0) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.line = int(line or 0)

    def as_reason(self) -> Dict[str, Any]:
        return {"code": self.code, "message": self.message, "line": self.line}


class FlowIRResult:
    """Structured IR plus the capability verdict and diagnostics."""

    def __init__(
        self,
        ir: Optional[Dict[str, Any]],
        reasons: List[Dict[str, Any]],
        imports: List[str],
        capabilities: Optional[List[str]] = None,
    ) -> None:
        self.ir = ir
        self.reasons = reasons
        self.imports = imports
        self.capabilities = list(capabilities or [])

    @property
    def supported(self) -> bool:
        return self.ir is not None and not self.reasons

    @property
    def status(self) -> str:
        return "structured" if self.supported else "unsupported"


class _TargetCompiler:
    def __init__(self, compiler: "_FlowCompiler") -> None:
        self.compiler = compiler

    def compile(self, node: ast.AST) -> Dict[str, Any]:
        if isinstance(node, ast.Name):
            return {"op": "name_target", "id": node.id}
        if isinstance(node, ast.Attribute):
            if node.attr.startswith("__"):
                raise FlowUnsupported("MCS-FLOW-003", f"禁止访问属性 {node.attr}", getattr(node, "lineno", 0))
            value = self.compiler.expression(node.value)
            return {"op": "attr_target", "value": value, "name": node.attr}
        if isinstance(node, ast.Subscript):
            value = self.compiler.expression(node.value)
            index = self.compiler.subscript_index(node)
            return {"op": "index_target", "value": value, "index": index}
        if isinstance(node, (ast.Tuple, ast.List)):
            items: List[Dict[str, Any]] = []
            star_index = -1
            for index, item in enumerate(node.elts):
                if isinstance(item, ast.Starred):
                    if star_index >= 0:
                        raise FlowUnsupported(
                            "MCS-FLOW-001",
                            "不支持多个星号解包赋值",
                            getattr(item, "lineno", 0),
                        )
                    star_index = index
                    items.append(self.compile(item.value))
                else:
                    items.append(self.compile(item))
            return {"op": "tuple_target", "items": items, "star_index": star_index}
        raise FlowUnsupported(
            "MCS-FLOW-001",
            f"不支持的赋值目标 {type(node).__name__}",
            getattr(node, "lineno", 0),
        )


class _FlowCompiler:
    def __init__(self, *, compat_imports: bool = False) -> None:
        self.reasons: List[Dict[str, Any]] = []
        self.imports: List[str] = []
        self.capabilities: set[str] = set()
        # One set per lexical scope: the method body is scope 0 and every
        # lambda pushes a child scope.  Pending checks record the scope depth so
        # a lambda parameter can never satisfy an outer name.
        self.scopes: List[set[str]] = [set()]
        # Depth -> names ever bound at that lexical depth.  Sibling lambdas
        # share an entry on purpose: checks are lenient about which sibling
        # bound a name, but never let a child scope satisfy its parent.
        self.lexical_scopes: List[set[str]] = [self.scopes[0]]
        self.pending_name_checks: List[Tuple[str, int, int]] = []
        self._targets = _TargetCompiler(self)
        self._depth = 0
        self.compat_imports = bool(compat_imports)

    # -- public entry ----------------------------------------------------
    def compile(self, flow_code: str, *, inputs: Optional[Dict[str, Any]] = None) -> FlowIRResult:
        code = flow_code if str(flow_code or "").strip() else "pass"
        wrapper = "async def __mcl_flow__():\n"
        indented = "\n".join(f"    {line}" for line in code.splitlines()) or "    pass"
        try:
            module = ast.parse(wrapper + indented)
        except SyntaxError as exc:
            return FlowIRResult(
                None,
                [{"code": "MCS-FLOW-001", "message": f"流程代码无法解析: {exc.msg}", "line": int(exc.lineno or 0)}],
                [],
            )
        function = module.body[0] if module.body else None
        if not isinstance(function, ast.AsyncFunctionDef):
            return FlowIRResult(
                None,
                [{"code": "MCS-FLOW-001", "message": "流程代码不是方法体", "line": 0}],
                [],
            )
        self.scopes = [set((inputs or {}).keys())]
        self.lexical_scopes = [self.scopes[0]]
        self._depth = len(function.body)
        body = self.statements(function.body)
        self._check_names()
        ir = {"version": FLOW_IR_VERSION, "body": body}
        return FlowIRResult(
            ir,
            list(self.reasons),
            sorted(set(self.imports)),
            sorted(self.capabilities),
        )

    # -- statements ------------------------------------------------------
    def statements(self, nodes: List[ast.stmt]) -> List[Dict[str, Any]]:
        result: List[Dict[str, Any]] = []
        for node in nodes:
            try:
                result.append(self.statement(node))
            except FlowUnsupported as exc:
                self.reasons.append(exc.as_reason())
        return result

    def statement(self, node: ast.stmt) -> Dict[str, Any]:
        line = getattr(node, "lineno", 0)
        if isinstance(node, ast.Assign):
            for target in node.targets:
                self._bind_target(target)
            targets = [self._targets.compile(target) for target in node.targets]
            return {
                "op": "assign",
                "line": line,
                "targets": targets,
                "value": self.expression(node.value),
            }
        if isinstance(node, ast.AnnAssign):
            if node.value is None:
                raise FlowUnsupported("MCS-FLOW-001", "不支持无值的类型标注语句", line)
            self._bind_target(node.target)
            return {
                "op": "assign",
                "line": line,
                "targets": [self._targets.compile(node.target)],
                "value": self.expression(node.value),
            }
        if isinstance(node, ast.AugAssign):
            self._bind_target(node.target)
            return {
                "op": "augassign",
                "line": line,
                "target": self._targets.compile(node.target),
                "operator": type(node.op).__name__,
                "value": self.expression(node.value),
            }
        if isinstance(node, ast.If):
            return {
                "op": "if",
                "line": line,
                "test": self.expression(node.test),
                "body": self.statements(node.body),
                "orelse": self.statements(node.orelse),
            }
        if isinstance(node, ast.For):
            self._bind_target(node.target)
            if node.orelse:
                raise FlowUnsupported("MCS-FLOW-001", "不支持 for/else", line)
            return {
                "op": "for",
                "line": line,
                "target": self._targets.compile(node.target),
                "iter": self.expression(node.iter),
                "body": self.statements(node.body),
                "orelse": [],
            }
        if isinstance(node, ast.While):
            if node.orelse:
                raise FlowUnsupported("MCS-FLOW-001", "不支持 while/else", line)
            return {
                "op": "while",
                "line": line,
                "test": self.expression(node.test),
                "body": self.statements(node.body),
                "orelse": [],
            }
        if isinstance(node, ast.Break):
            return {"op": "break", "line": line}
        if isinstance(node, ast.Continue):
            return {"op": "continue", "line": line}
        if isinstance(node, ast.Return):
            return {
                "op": "return",
                "line": line,
                "value": self.expression(node.value) if node.value is not None else None,
            }
        if isinstance(node, ast.Raise):
            return {
                "op": "raise",
                "line": line,
                "exc": self.expression(node.exc) if node.exc is not None else None,
                "cause": self.expression(node.cause) if node.cause is not None else None,
            }
        if isinstance(node, ast.Try):
            handlers = []
            for handler in node.handlers:
                if handler.name:
                    self.scopes[-1].add(handler.name)
                handlers.append(
                    {
                        "type": self.expression(handler.type) if handler.type is not None else None,
                        "name": handler.name,
                        "body": self.statements(handler.body),
                    }
                )
            return {
                "op": "try",
                "line": line,
                "body": self.statements(node.body),
                "handlers": handlers,
                "orelse": self.statements(node.orelse),
                "finalbody": self.statements(node.finalbody),
            }
        if isinstance(node, ast.Import):
            names = []
            for alias in node.names:
                module = alias.name
                self._require_module(module, line)
                bound = alias.asname or module.split(".")[0]
                self.scopes[-1].add(bound)
                names.append({"name": module, "as": alias.asname})
            return {"op": "import", "line": line, "module": "", "names": names, "level": 0}
        if isinstance(node, ast.ImportFrom):
            module = node.module or ""
            self._require_module(module, line, level=node.level)
            names = []
            for alias in node.names:
                self.scopes[-1].add(alias.asname or alias.name)
                names.append({"name": alias.name, "as": alias.asname})
            return {"op": "import", "line": line, "module": module, "names": names, "level": node.level}
        if isinstance(node, ast.With):
            items = []
            for item in node.items:
                if item.optional_vars is not None:
                    self._bind_target(item.optional_vars)
                items.append(
                    {
                        "context": self.expression(item.context_expr),
                        "optional_vars": (
                            self._targets.compile(item.optional_vars)
                            if item.optional_vars is not None
                            else None
                        ),
                    }
                )
            return {
                "op": "with",
                "line": line,
                "items": items,
                "body": self.statements(node.body),
            }
        if isinstance(node, ast.Expr):
            return {"op": "expr", "line": line, "value": self.expression(node.value)}
        if isinstance(node, ast.Pass):
            return {"op": "pass", "line": line}
        if isinstance(node, ast.Delete):
            return {
                "op": "delete",
                "line": line,
                "targets": [self._targets.compile(target) for target in node.targets],
            }
        if isinstance(node, ast.FunctionDef) or isinstance(node, ast.AsyncFunctionDef):
            if node.decorator_list:
                raise FlowUnsupported("MCS-FLOW-004", "方法体内不支持装饰器", line)
            raise FlowUnsupported("MCS-FLOW-001", "方法体内不支持嵌套函数定义", line)
        if isinstance(node, ast.ClassDef):
            raise FlowUnsupported("MCS-FLOW-004", "不支持类 / 元类定义", line)
        if isinstance(node, (ast.With, ast.AsyncWith)):
            raise FlowUnsupported("MCS-FLOW-001", "不支持 async with", line)
        if isinstance(node, (ast.Global, ast.Nonlocal)):
            raise FlowUnsupported("MCS-FLOW-001", "不支持 global/nonlocal", line)
        if isinstance(node, (ast.Yield, ast.YieldFrom)):
            raise FlowUnsupported("MCS-FLOW-001", "不支持 yield（无语料依据，生成器表达式已支持）", line)
        if isinstance(node, (ast.Match,)):  # pragma: no cover - Python >= 3.10
            raise FlowUnsupported("MCS-FLOW-001", "不支持 match 语句", line)
        if isinstance(node, getattr(ast, "TryStar", ())):  # Python >= 3.11
            raise FlowUnsupported("MCS-FLOW-001", "不支持 except* 语句", line)
        raise FlowUnsupported(
            "MCS-FLOW-001",
            f"不支持的语句 {type(node).__name__}",
            line,
        )

    def _require_module(self, module: str, line: int, *, level: int = 0) -> None:
        root = module.split(".")[0] if module else ""
        allowed = set(ALLOWED_IMPORT_MODULES)
        if self.compat_imports:
            allowed |= set(LOWERED_IMPORT_MODULES)
        if level or not root or root not in allowed:
            if root in LOWERED_IMPORT_MODULES:
                suffix = "（需要开启 MCL_CAP_COMPAT_IMPORTS 的端口 lowering）"
            else:
                suffix = ""
            raise FlowUnsupported(
                "MCS-FLOW-002",
                f"不可用的能力模块 {module or '<relative import>'}；可用: {', '.join(sorted(allowed))}{suffix}",
                line,
            )
        self.imports.append(root)
        for capability in IMPORT_CAPABILITIES.get(root, ()):
            self.capabilities.add(capability)

    def _bind_target(self, node: ast.AST) -> None:
        for child in ast.walk(node):
            if isinstance(child, ast.Name) and isinstance(child.ctx, ast.Store):
                self.scopes[-1].add(child.id)

    # -- expressions -----------------------------------------------------
    def expression(self, node: Optional[ast.AST]) -> Dict[str, Any]:
        line = getattr(node, "lineno", 0) if node is not None else 0
        if node is None:
            return {"op": "const", "value": None, "line": line}
        if isinstance(node, ast.Constant):
            if isinstance(node.value, (bytes, bytearray)):
                return {"op": "bytes", "hex": bytes(node.value).hex(), "line": line}
            return {"op": "const", "value": node.value, "line": line}
        if isinstance(node, ast.Name):
            if isinstance(node.ctx, ast.Store):
                self.scopes[-1].add(node.id)
            else:
                if node.id in CAPABILITY_NAMES:
                    self.capabilities.add(node.id)
                elif node.id in CAPABILITY_BUILTINS:
                    self.capabilities.add(CAPABILITY_BUILTINS[node.id])
                self.pending_name_checks.append((node.id, line, len(self.scopes) - 1))
            return {"op": "name", "id": node.id, "line": line}
        if isinstance(node, ast.Attribute):
            if node.attr.startswith("__"):
                raise FlowUnsupported("MCS-FLOW-003", f"禁止访问属性 {node.attr}", line)
            return {
                "op": "attr",
                "value": self.expression(node.value),
                "name": node.attr,
                "line": line,
            }
        if isinstance(node, ast.Subscript):
            return {
                "op": "subscript",
                "value": self.expression(node.value),
                "index": self.subscript_index(node),
                "line": line,
            }
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in {"exec", "eval", "compile", "__import__"}:
                raise FlowUnsupported(
                    "MCS-FLOW-004",
                    f"禁止动态执行 {node.func.id}()；宿主能力请使用契约中的能力端口",
                    line,
                )
            args: List[Dict[str, Any]] = []
            for argument in node.args:
                if isinstance(argument, ast.Starred):
                    args.append({"op": "starred", "value": self.expression(argument.value), "line": line})
                else:
                    args.append(self.expression(argument))
            kwargs: List[Dict[str, Any]] = []
            for keyword in node.keywords:
                if keyword.arg is None:
                    kwargs.append({"name": None, "value": self.expression(keyword.value)})
                else:
                    kwargs.append({"name": keyword.arg, "value": self.expression(keyword.value)})
            return {
                "op": "call",
                "func": self.expression(node.func),
                "args": args,
                "kwargs": kwargs,
                "line": line,
            }
        if isinstance(node, ast.BinOp):
            return {
                "op": "bin",
                "operator": type(node.op).__name__,
                "left": self.expression(node.left),
                "right": self.expression(node.right),
                "line": line,
            }
        if isinstance(node, ast.BoolOp):
            return {
                "op": "bool",
                "operator": type(node.op).__name__,
                "values": [self.expression(value) for value in node.values],
                "line": line,
            }
        if isinstance(node, ast.UnaryOp):
            return {
                "op": "unary",
                "operator": type(node.op).__name__,
                "operand": self.expression(node.operand),
                "line": line,
            }
        if isinstance(node, ast.Compare):
            return {
                "op": "compare",
                "left": self.expression(node.left),
                "comparators": [
                    {"operator": type(operator).__name__, "value": self.expression(value)}
                    for operator, value in zip(node.ops, node.comparators)
                ],
                "line": line,
            }
        if isinstance(node, ast.IfExp):
            return {
                "op": "ifexp",
                "test": self.expression(node.test),
                "body": self.expression(node.body),
                "orelse": self.expression(node.orelse),
                "line": line,
            }
        if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
            kind = {ast.List: "list", ast.Tuple: "tuple", ast.Set: "set"}[type(node)]
            items = []
            for item in node.elts:
                if isinstance(item, ast.Starred):
                    items.append({"op": "starred", "value": self.expression(item.value), "line": line})
                else:
                    items.append(self.expression(item))
            return {"op": kind, "items": items, "line": line}
        if isinstance(node, ast.Dict):
            keys = []
            values = []
            for key, value in zip(node.keys, node.values):
                keys.append(self.expression(key) if key is not None else None)
                values.append(self.expression(value))
            return {"op": "dict", "keys": keys, "values": values, "line": line}
        if isinstance(node, ast.JoinedStr):
            parts = []
            for value in node.values:
                if isinstance(value, ast.Constant):
                    parts.append({"text": str(value.value)})
                elif isinstance(value, ast.FormattedValue):
                    parts.append(
                        {
                            "value": self.expression(value.value),
                            "conversion": value.conversion,
                            "format_spec": (
                                self.expression(value.format_spec)
                                if value.format_spec is not None
                                else None
                            ),
                        }
                    )
                else:
                    raise FlowUnsupported("MCS-FLOW-001", "不支持的字符串插值", line)
            return {"op": "fstring", "parts": parts, "line": line}
        if isinstance(node, ast.Await):
            return {"op": "await", "value": self.expression(node.value), "line": line}
        if isinstance(node, ast.NamedExpr):
            self.scopes[-1].add(node.target.id)
            return {
                "op": "assign_expr",
                "target": {"op": "name_target", "id": node.target.id},
                "value": self.expression(node.value),
                "line": line,
            }
        if isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
            return self.comprehension(node)
        if isinstance(node, ast.Lambda):
            return self.lambda_expression(node)
        raise FlowUnsupported(
            "MCS-FLOW-001",
            f"不支持的表达式 {type(node).__name__}",
            line,
        )

    def lambda_expression(self, node: ast.Lambda) -> Dict[str, Any]:
        """Compile ``lambda`` into a closure node.

        Only the forms the corpus uses (positional parameters with optional
        defaults) are supported; ``*args`` / ``**kwargs`` stay diagnostics so a
        lambda can never smuggle an unbounded calling convention into a method.
        """

        line = getattr(node, "lineno", 0)
        arguments = node.args
        if arguments.vararg is not None or arguments.kwarg is not None:
            raise FlowUnsupported("MCS-FLOW-001", "不支持 lambda 的 *args/**kwargs", line)
        if arguments.kwonlyargs or arguments.posonlyargs:
            raise FlowUnsupported("MCS-FLOW-001", "不支持 lambda 的仅位置/仅关键字参数", line)
        params: List[Dict[str, Any]] = []
        scope: set[str] = set()
        for argument in arguments.args:
            if argument.arg in scope:
                raise FlowUnsupported("MCS-FLOW-001", f"lambda 参数重复: {argument.arg}", line)
            scope.add(argument.arg)
            params.append({"name": argument.arg, "default": None})
        defaults = list(arguments.defaults)
        if defaults:
            offset = len(params) - len(defaults)
            for index, default in enumerate(defaults):
                params[offset + index]["default"] = self.expression(default)
        self.scopes.append(scope)
        depth = len(self.scopes) - 1
        if len(self.lexical_scopes) <= depth:
            self.lexical_scopes.append(set())
        try:
            body = self.expression(node.body)
        finally:
            self.lexical_scopes[depth] |= self.scopes.pop()
        return {"op": "lambda", "params": params, "body": body, "line": line}

    def comprehension(self, node: ast.AST) -> Dict[str, Any]:
        line = getattr(node, "lineno", 0)
        clauses: List[Dict[str, Any]] = []
        self.scopes.append(set())
        depth = len(self.scopes) - 1
        if len(self.lexical_scopes) <= depth:
            self.lexical_scopes.append(set())
        try:
            for generator in node.generators:
                if getattr(generator, "is_async", 0):
                    raise FlowUnsupported("MCS-FLOW-001", "不支持 async 推导", line)
                self._bind_target(generator.target)
                clauses.append(
                    {
                        "target": self._targets.compile(generator.target),
                        "iter": self.expression(generator.iter),
                        "ifs": [self.expression(condition) for condition in generator.ifs],
                    }
                )
            if isinstance(node, ast.DictComp):
                return {
                    "op": "comprehension",
                    "kind": "dict",
                    "key": self.expression(node.key),
                    "value": self.expression(node.value),
                    "clauses": clauses,
                    "line": line,
                }
            kind = {
                ast.ListComp: "list",
                ast.SetComp: "set",
                ast.GeneratorExp: "generator",
            }[type(node)]
            return {
                "op": "comprehension",
                "kind": kind,
                "key": None,
                "value": self.expression(node.elt),
                "clauses": clauses,
                "line": line,
            }
        finally:
            self.lexical_scopes[depth] |= self.scopes.pop()

    def subscript_index(self, node: ast.Subscript) -> Dict[str, Any]:
        index = node.slice
        if isinstance(index, ast.Slice):
            return {
                "op": "slice",
                "lower": self.expression(index.lower) if index.lower is not None else None,
                "upper": self.expression(index.upper) if index.upper is not None else None,
                "step": self.expression(index.step) if index.step is not None else None,
                "line": getattr(node, "lineno", 0),
            }
        if isinstance(index, ast.Tuple):
            return {
                "op": "tuple",
                "items": [self.expression(item) for item in index.elts],
                "line": getattr(node, "lineno", 0),
            }
        return self.expression(index)

    # -- name/capability validation --------------------------------------
    def _check_names(self) -> None:
        allowed = (
            ALLOWED_BUILTINS
            | ALLOWED_EXCEPTIONS
            | CAPABILITY_NAMES
            | {"True", "False", "None", "self", "db", "ctx", "mcs"}
        )
        if self.compat_imports:
            allowed = allowed | set(CAPABILITY_BUILTINS)
        bound_anywhere: set[str] = set()
        for scope in self.lexical_scopes:
            bound_anywhere |= scope
        # A local variable named like a capability shadows it; do not report it
        # as a port requirement (the runtime resolves locals first).
        for capability_name in list(self.capabilities):
            if capability_name in CAPABILITY_NAMES and capability_name in bound_anywhere:
                self.capabilities.discard(capability_name)
        for builtin_name, port_name in CAPABILITY_BUILTINS.items():
            if builtin_name in bound_anywhere:
                self.capabilities.discard(port_name)
        for name, line, depth in self.pending_name_checks:
            visible: set[str] = set()
            for index in range(0, min(depth, len(self.lexical_scopes) - 1) + 1):
                visible |= self.lexical_scopes[index]
            if name in visible or name in allowed:
                continue
            self.reasons.append(
                {
                    "code": "MCS-FLOW-002",
                    "message": f"未定义或不可用的名称 {name}；如需宿主能力请在契约中声明",
                    "line": line,
                }
            )


def compile_flow(
    flow_code: str,
    *,
    inputs: Optional[Dict[str, Any]] = None,
    compat_imports: bool = False,
) -> FlowIRResult:
    """Compile one method body into the structured execution IR.

    ``compat_imports`` enables the opt-in lowering of a curated set of
    standard-library shapes onto host capability ports.  It is off by default:
    without it those imports remain compile-time ``MCS-FLOW-002`` gaps and the
    method stays on the legacy executor under ``compat``.
    """

    return _FlowCompiler(compat_imports=compat_imports).compile(flow_code, inputs=inputs)


RUNTIME_SELF_ATTRIBUTES = frozenset(
    {
        "data",
        "db",
        "route",
        "navigate",
        "back",
        "replace",
        "call",
        "execute_skill",
        "call_mcp",
        "trigger_agent_session",
        "get_view_component",
    }
)


def page_state_reads_from_ir(ir: Optional[Dict[str, Any]]) -> List[str]:
    """`self.<name>` roots a structured method reads from the page state."""

    found: set[str] = set()
    for instruction in iter_instructions(ir):
        if instruction.get("op") != "attr":
            continue
        owner = instruction.get("value") or {}
        if owner.get("op") != "name" or owner.get("id") != "self":
            continue
        name = str(instruction.get("name") or "")
        if name and not name.startswith("__") and name not in RUNTIME_SELF_ATTRIBUTES:
            found.add(name)
    return sorted(found)


def page_state_reads_from_code(code: str) -> List[str]:
    """`self.<name>` roots a legacy (exec) method reads from the page state."""

    try:
        module = ast.parse(code)
    except SyntaxError:
        return []
    found: set[str] = set()
    for node in ast.walk(module):
        if not isinstance(node, ast.Attribute) or not isinstance(node.ctx, ast.Load):
            continue
        if isinstance(node.value, ast.Name) and node.value.id == "self":
            name = str(node.attr or "")
            if name and not name.startswith("__") and name not in RUNTIME_SELF_ATTRIBUTES:
                found.add(name)
    return sorted(found)


def iter_instructions(ir: Optional[Dict[str, Any]]):
    """Yield every instruction/expression dict in an IR (diagnostics helpers)."""

    if not ir:
        return
    stack: List[Any] = [ir.get("body") or []]
    while stack:
        item = stack.pop()
        if isinstance(item, list):
            stack.extend(reversed(item))
            continue
        if not isinstance(item, dict):
            continue
        if "op" in item:
            yield item
        for value in item.values():
            if isinstance(value, (dict, list)):
                stack.append(value)
