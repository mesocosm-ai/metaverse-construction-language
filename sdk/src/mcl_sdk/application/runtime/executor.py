import ast
import asyncio
import copy
import hashlib
import inspect
import json
import logging
import os
import re
import textwrap
import time
import uuid
from collections import OrderedDict
from datetime import datetime, timezone
from threading import RLock, Thread
from types import SimpleNamespace
from typing import Callable, Dict, Any, Iterable, List, Mapping, Optional, Set
from mcl_sdk.model import BaseModel, Field
from ...domain.contract.fallback import FallbackAction, FallbackStage, FallbackCategory, FallbackImpactScope
from ...domain.contract.error import ServiceErrorObject, ErrorCategory
from ...domain.contract.schema import (
    ExecutionIRMethod,
    ExecutionMode,
    MethodNamespace,
    RuntimeMode,
)
from ...domain.contract.data import (
    DataQueryError,
    DataRecordChange,
    DataStoreError,
)
from ...domain.contract.pages import PageRouteError, normalize_route, resolve_navigation_target
from .datastore import DataStorePort, DbFacade
from .compiled import CompiledFlowInterpreter, compile_program
from .interpreter import (
    Bindings,
    ExecutionBudget,
    ExecutionControlError,
    FlowInterpreter,
    InterpretationError,
)
from ...domain.contract.skill import (
    AgentSessionInvocationPayload,
    McpInvocationPayload,
    SkillExecutionResult,
    SkillInvocationPayload,
    agent_session_result,
    agent_session_state_result,
    parse_agent_session_call,
    parse_agent_session_state_call,
)
from ...infrastructure.repository.snapshot_repo import SnapshotRepository

logger = logging.getLogger(__name__)


def _normalize_route_or_entry(route: object) -> str:
    try:
        return normalize_route(str(route or "/"))
    except PageRouteError:
        return "/"


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)) or default)
    except (TypeError, ValueError):
        return default


def _bounded_json_size(value: Any, limit: int) -> int:
    """Approximate the JSON size of a return value/patch and short-circuit.

    The runtime only needs a bound, not an exact serialization: walking plain
    containers and summing string/bytes/primitive sizes is enough to reject a
    pathological return before it is serialized again and written to the wire.
    """

    if limit <= 0:
        return 0
    total = 0
    stack: List[Any] = [value]
    while stack:
        item = stack.pop()
        if item is None or isinstance(item, bool):
            total += 5
        elif isinstance(item, (int, float)):
            total += 24
        elif isinstance(item, str):
            total += len(item) + 2
        elif isinstance(item, (bytes, bytearray)):
            total += (len(item) * 4 // 3) + 2
        elif isinstance(item, Mapping):
            total += 2
            for key, child in item.items():
                total += 2
                if isinstance(key, str):
                    total += len(key) + 2
                stack.append(child)
        elif isinstance(item, (list, tuple, set, frozenset)):
            total += 2
            stack.extend(item)
        else:
            total += 64
        if total > limit:
            return total
    return total


class _ServiceBridge:
    """``mcs`` object for the structured interpreter.

    Builtin bridges (``execute_skill``/``call_mcp``/``trigger_agent_session``/
    ``get_view_component``) resolve to the sandbox callables; every other name
    is a service-namespace method call.
    """

    _BUILTINS = frozenset({"execute_skill", "call_mcp", "trigger_agent_session", "agent_session_state", "get_view_component"})

    def __init__(self, call_service: Callable[..., Any], sandbox: Any) -> None:
        self._call_service = call_service
        self._sandbox = sandbox

    def __getattr__(self, name: str) -> Any:
        if name.startswith("__") or name in {"_call_service", "_sandbox", "_BUILTINS"}:
            raise AttributeError(name)
        if name in self._BUILTINS:
            return getattr(self._sandbox, name)

        def invoke(*args: Any, **kwargs: Any) -> Any:
            return self._call_service(name, *args, **kwargs)

        return invoke


def _capability_modules() -> Dict[str, Any]:
    """Read-only standard-library capability namespaces for the interpreter."""

    import datetime as datetime_module
    import json as json_module
    import math as math_module
    import re as re_module
    import uuid as uuid_module

    return {
        "uuid": uuid_module,
        "json": json_module,
        "datetime": datetime_module,
        "math": math_module,
        "re": re_module,
    }


class MethodLookupError(RuntimeError):
    """Resolution failure that carries a stable contract error code."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message

_MISSING = object()


class _SpaceDataOutcome:
    """What one method invocation did to ``self.data`` and ``db``."""

    __slots__ = (
        "state",
        "result",
        "data",
        "changed",
        "removed",
        "record_changes",
        "touched_collections",
        "state_patch",
        "state_removed",
        "execution_mode",
        "legacy_reason",
        "namespace",
        "route",
        "timings",
    )

    def __init__(
        self,
        state: Dict[str, Any],
        result: Any,
        data: Optional[Dict[str, Any]],
        changed: Dict[str, Any],
        removed: List[str],
        record_changes: List[DataRecordChange],
        touched_collections: List[str],
        state_patch: Optional[Dict[str, Any]] = None,
        state_removed: Optional[List[str]] = None,
        execution_mode: str = ExecutionMode.LEGACY.value,
        legacy_reason: str = "",
        namespace: str = MethodNamespace.SERVICE.value,
        route: str = "",
        timings: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.state = state
        self.result = result
        self.data = data
        self.changed = changed
        self.removed = removed
        self.record_changes = record_changes
        self.touched_collections = touched_collections
        self.state_patch = dict(state_patch or {})
        self.state_removed = list(state_removed or [])
        self.execution_mode = execution_mode
        self.legacy_reason = legacy_reason
        self.namespace = namespace
        self.route = route
        self.timings = dict(timings or {})

    @property
    def is_dirty(self) -> bool:
        return bool(self.changed or self.removed or self.record_changes)


def run_awaitable(result: Any) -> Any:
    """Resolve an awaitable from sync bridge code.

    MCL methods are themselves executed by ``asyncio.run``.  A synchronous
    bridge callback invoked by such a method therefore cannot call
    ``asyncio.run`` again on the same thread.  Run the nested awaitable on a
    short-lived worker thread when the current thread already owns a loop.
    """
    if not inspect.isawaitable(result):
        return result
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(result)

    output: Dict[str, Any] = {}
    error: Dict[str, BaseException] = {}

    def _runner() -> None:
        try:
            output["value"] = asyncio.run(result)
        except BaseException as exc:  # pragma: no cover - propagated below
            error["value"] = exc

    thread = Thread(target=_runner, daemon=True)
    thread.start()
    thread.join()
    if "value" in error:
        raise error["value"]
    return output.get("value")

class ExecuteRequest(BaseModel):
    snapshot_id: str
    method_name: str
    input_params: Dict[str, Any]
    contract_version: str = "2.0.0"

class ExecuteResponse(BaseModel):
    is_success: bool
    return_data: Optional[Dict[str, Any]] = None
    method_return_data: Optional[Any] = None
    # Runtime V2: page-state delta computed from the touched roots.  ``return_data``
    # stays the full projection for the legacy wire contract and ``get_state``.
    state_patch: Dict[str, Any] = Field(default_factory=dict)
    state_removed_keys: List[str] = Field(default_factory=list)
    state_version: int = 0
    stale: bool = False
    # Which executor/namespace/route served this call (audit trail for compat).
    namespace: str = "service"
    route: str = "/"
    execution_mode: str = "legacy"
    legacy_reason: str = ""
    # Concrete structured engine (``compiled`` / ``tree``); ``legacy`` for the
    # old executor.  Additive so old callers keep working.
    engine: str = "legacy"
    timings: Dict[str, Any] = Field(default_factory=dict)
    # Full document. Only populated when the caller asks for it (bootstrap,
    # explicit refresh); the per-invoke path uses ``space_data_patch`` instead.
    space_data: Optional[Dict[str, Any]] = None
    space_data_patch: Dict[str, Any] = Field(default_factory=dict)
    removed_roots: List[str] = Field(default_factory=list)
    record_changes: List[Dict[str, Any]] = Field(default_factory=list)
    touched_collections: List[str] = Field(default_factory=list)
    is_data_dirty: bool = False
    structured_error: Optional[ServiceErrorObject] = None
    fallback_actions: List[FallbackAction] = Field(default_factory=list)
    client_actions: List[Dict[str, Any]] = Field(default_factory=list)

class ServiceFallbackManager:
    def create_type_coercion_fallback(self, field_name: str, original_value: Any, coerced_value: Any) -> FallbackAction:
        return FallbackAction(
            action_id=uuid.uuid4().hex,
            trigger_stage=FallbackStage.EXECUTION,
            trigger_reason=f"Type coercion for field {field_name}: {original_value} -> {coerced_value}",
            fallback_category=FallbackCategory.TYPE_COERCION_FALLBACK,
            impact_scope=FallbackImpactScope.FIELD_LEVEL,
            fallback_summary=f"Coerced value for {field_name}",
            is_visible_to_user=False
        )
        
    def create_service_error_fallback(self, trace_id: str, error_msg: str) -> ServiceErrorObject:
        return ServiceErrorObject(
            error_code="EXEC-001",
            error_category=ErrorCategory.RUNTIME_ERROR,
            error_message=error_msg,
            is_retryable=True,
            suggested_action="Check input parameters and try again",
            request_trace_id=trace_id
        )


class SpaceDataChanges:
    """Only the roots one method actually touched.

    ``changed`` maps a root key to its new plain value; ``removed`` lists root
    keys the method deleted.  Together they let a host persist one root instead
    of rewriting the whole Space document.
    """

    __slots__ = ("changed", "removed")

    def __init__(self, changed: Optional[Dict[str, Any]] = None, removed: Optional[List[str]] = None) -> None:
        self.changed: Dict[str, Any] = dict(changed or {})
        self.removed: List[str] = list(removed or [])

    def __bool__(self) -> bool:
        return bool(self.changed or self.removed)

    @property
    def dirty_roots(self) -> List[str]:
        return sorted(set(self.changed) | set(self.removed))

    def as_dict(self) -> Dict[str, Any]:
        return {"changed": dict(self.changed), "removed": list(self.removed)}


class _SpaceDataProxy(dict):
    """``self.data`` with per-root change tracking and lazy root loading.

    The previous implementation deep-copied the entire Space document on every
    method call and compared the whole document afterwards, so every invoke cost
    O(document).  This proxy copies a root only when method code actually reads
    it, and reports changes per root, so a method that touches ``reports`` costs
    O(reports) instead of O(document).

    ``root_loader`` is an optional host callback that loads one root on demand;
    ``root_keys`` lets the proxy answer ``keys()``/``in`` without loading
    anything.
    """

    def __init__(
        self,
        initial_data: Optional[Dict[str, Any]] = None,
        *,
        root_loader: Optional[Callable[[str], Any]] = None,
        root_keys: Optional[Iterable[Any]] = None,
    ):
        super().__init__(dict(initial_data or {}))
        self._root_loader = root_loader
        self._root_keys: Set[str] = {str(key) for key in (root_keys or ())}
        self._root_keys.update(str(key) for key in dict.keys(self))
        # Pristine copy of every root that method code read or wrote.
        self._snapshots: Dict[str, Any] = {}
        self._explicit_dirty: Set[str] = set()
        self._overlay_keys: Optional[set] = None
        self._overlay_base: Optional[Set[str]] = None

    # -- lazy roots ----------------------------------------------------
    def _ensure_root_loaded(self, key: Any) -> None:
        if dict.__contains__(self, key) or self._root_loader is None:
            return
        name = str(key)
        if name not in self._root_keys:
            return
        value = self._root_loader(name)
        dict.__setitem__(self, name, value)

    def __getitem__(self, key: Any) -> Any:
        self._ensure_root_loaded(key)
        if not dict.__contains__(self, key):
            raise KeyError(key)
        # Copy on read: method code mutates the returned root in place, so the
        # live root must be a private copy while the baseline keeps pointing at
        # the caller's untouched document.
        #
        # A root this invoke already wrote is not pristine: recording its
        # current value as the baseline would erase the write from
        # ``changes()``.  That case (write then read, e.g. a seed followed by a
        # restore check) is exactly why the write must stay in the patch.
        name = str(key)
        if name not in self._snapshots and name not in self._explicit_dirty:
            original = dict.__getitem__(self, key)
            self._snapshots[name] = original
            dict.__setitem__(self, name, copy.deepcopy(original))
        return dict.__getitem__(self, key)

    def get(self, key: Any, default: Any = None) -> Any:
        self._ensure_root_loaded(key)
        if not dict.__contains__(self, key):
            return default
        return self.__getitem__(key)

    def __contains__(self, key: Any) -> bool:
        if dict.__contains__(self, key):
            return True
        return str(key) in self._root_keys and self._root_loader is not None

    def __iter__(self):
        return iter(self.keys())

    def keys(self):  # type: ignore[override]
        missing = {name for name in self._root_keys if not dict.__contains__(self, name)}
        return list(dict.keys(self)) + sorted(missing)

    def __len__(self) -> int:
        return len(self.keys())

    # -- dirty tracking ------------------------------------------------
    def _touch(self, key: Any) -> None:
        name = str(key)
        self._explicit_dirty.add(name)
        if self._overlay_keys is not None:
            self._overlay_keys.add(name)

    @property
    def is_dirty(self) -> bool:
        changes = self.changes()
        return bool(changes)

    def changes(self) -> SpaceDataChanges:
        changed: Dict[str, Any] = {}
        removed: List[str] = []
        for name in sorted(set(self._snapshots) | self._explicit_dirty):
            if not dict.__contains__(self, name):
                if name in self._snapshots or name in self._root_keys:
                    removed.append(name)
                continue
            value = dict.__getitem__(self, name)
            before = self._snapshots.get(name, _MISSING)
            if before is _MISSING:
                changed[name] = _plain_state_value(value)
                continue
            if before != value:
                changed[name] = _plain_state_value(value)
        return SpaceDataChanges(changed, removed)

    def loaded_items(self):
        """Roots already in memory; never triggers a lazy load."""
        return [(key, value) for key, value in dict.items(self)]

    def to_plain_dict(self) -> Dict[str, Any]:
        for name in list(self._root_keys):
            self._ensure_root_loaded(name)
        return {key: _plain_state_value(value) for key, value in dict.items(self)}

    def begin_overlay_tracking(self) -> None:
        """Record only edits made after an agent turn has been detached."""
        self._snapshots = {}
        self._explicit_dirty = set()
        self._overlay_keys = set()
        self._overlay_base = {str(key) for key in dict.keys(self)}

    def overlay_keys(self) -> Optional[List[str]]:
        if self._overlay_keys is None:
            return None
        return sorted(str(key) for key in self._overlay_keys)

    def adopt(self, next_data: Optional[Dict[str, Any]]) -> None:
        """Replace the document as a new baseline without counting it as an edit."""
        self._set_document(copy.deepcopy(dict(next_data or {})))

    def _set_document(self, clean_data: Dict[str, Any]) -> None:
        """Install a document and reset tracking; callers decide what is dirty."""
        super().clear()
        super().update(clean_data)
        self._root_keys = {str(key) for key in dict.keys(self)}
        self._snapshots = {}
        self._explicit_dirty = set()

    def _original_root(self, name: str) -> Any:
        """The pristine value of one root before this invoke, or ``_MISSING``.

        The baseline lives in ``_snapshots`` once method code has read or
        written the root.  For roots never touched by this method the live
        entry is still pristine, so it can be used directly; unloaded roots go
        through ``root_loader`` only when the replacement document includes
        them.
        """
        if name in self._snapshots:
            snapshot = self._snapshots[name]
            return _MISSING if snapshot is _MISSING else copy.deepcopy(snapshot)
        if dict.__contains__(self, name):
            return copy.deepcopy(dict.__getitem__(self, name))
        if self._root_loader is not None:
            return copy.deepcopy(self._root_loader(name))
        return _MISSING

    def replace(self, next_data: Optional[Dict[str, Any]]) -> None:
        """Replace the whole document and report the net change per root.

        ``self.data = {...}`` means "this is the new document": roots missing
        from ``next_data`` are removed.  The diff must use the pristine
        baseline, not the current live value, otherwise
        ``d = self.data; d["a"] = 3; self.data = d`` erases its own change.
        Removed roots are reported by key without loading their values.
        """
        clean_data = copy.deepcopy(dict(next_data or {}))
        next_names = {str(key) for key in clean_data}
        previous_names = set(self._root_keys)
        originals = {
            name: self._original_root(name)
            for name in previous_names & next_names
        }
        self._set_document(clean_data)
        for key, value in clean_data.items():
            name = str(key)
            original = originals.get(name, _MISSING)
            if original is _MISSING or original != value:
                self._snapshots[name] = original
                self._explicit_dirty.add(name)
        for name in previous_names - next_names:
            self._snapshots[name] = _MISSING
            self._explicit_dirty.add(name)
        if self._overlay_keys is not None:
            self._overlay_keys.update(self._explicit_dirty)

    # -- writes --------------------------------------------------------
    def _snapshot_before_write(self, key: Any) -> None:
        name = str(key)
        if name in self._snapshots or not dict.__contains__(self, key):
            return
        # Keep the caller's object as the pristine baseline; the dict entry is
        # about to be replaced by the method's value.
        self._snapshots[name] = dict.__getitem__(self, key)

    def __setitem__(self, key: Any, value: Any) -> None:
        self._ensure_root_loaded(key)
        self._snapshot_before_write(key)
        self._touch(key)
        self._root_keys.add(str(key))
        super().__setitem__(key, value)

    def __delitem__(self, key: Any) -> None:
        self._ensure_root_loaded(key)
        self._snapshot_before_write(key)
        self._touch(key)
        super().__delitem__(key)

    def clear(self) -> None:
        # Lazy roots are not in the dict, but clearing the document removes
        # them too; mark every known root so the removal reaches the patch.
        names = set(self._root_keys) | {str(key) for key in dict.keys(self)}
        for name in names:
            self._touch(name)
            self._snapshots.setdefault(name, _MISSING)
        super().clear()
        self._root_keys = set()

    def pop(self, key: Any, default: Any = None) -> Any:
        self._ensure_root_loaded(key)
        if dict.__contains__(self, key):
            self._touch(key)
        return super().pop(key, default)

    def popitem(self) -> Any:
        key = next(iter(dict.keys(self)), None)
        if key is None:
            raise KeyError("popitem(): dictionary is empty")
        self._touch(key)
        return super().popitem()

    def setdefault(self, key: Any, default: Any = None) -> Any:
        self._ensure_root_loaded(key)
        if not dict.__contains__(self, key):
            self[key] = default
            return dict.__getitem__(self, key)
        return self.__getitem__(key)

    def update(self, *args: Any, **kwargs: Any) -> None:
        incoming = dict(*args, **kwargs)
        for key, value in incoming.items():
            self[key] = value


def _plain_state_value(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _plain_state_value(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_plain_state_value(item) for item in value]
    return value


def _observe_value(value: Any, notify: Callable[[], None]) -> Any:
    if isinstance(value, dict):
        return _ObservedDict(value, notify)
    if isinstance(value, list):
        return _ObservedList(value, notify)
    return value


class _ObservedDict(dict):
    def __init__(self, value: Dict[str, Any], notify: Callable[[], None]):
        super().__init__((key, _observe_value(item, notify)) for key, item in value.items())
        self._notify = notify

    def __setitem__(self, key: Any, value: Any) -> None:
        next_value = _observe_value(value, self._notify)
        if key in self and _plain_state_value(self[key]) == _plain_state_value(next_value):
            return
        super().__setitem__(key, next_value)
        self._notify()

    def __delitem__(self, key: Any) -> None:
        super().__delitem__(key)
        self._notify()

    def update(self, *args: Any, **kwargs: Any) -> None:
        for key, value in dict(*args, **kwargs).items():
            self[key] = value

    def __ior__(self, other: Any):
        self.update(other)
        return self

    def pop(self, key: Any, *default: Any) -> Any:
        if key not in self:
            return super().pop(key, *default)
        value = super().pop(key)
        self._notify()
        return value

    def popitem(self) -> Any:
        value = super().popitem()
        self._notify()
        return value

    def clear(self) -> None:
        if self:
            super().clear()
            self._notify()

    def setdefault(self, key: Any, default: Any = None) -> Any:
        if key not in self:
            self[key] = default
        return self[key]


class _ObservedList(list):
    def __init__(self, value: List[Any], notify: Callable[[], None]):
        super().__init__(_observe_value(item, notify) for item in value)
        self._notify = notify

    def __setitem__(self, index: Any, value: Any) -> None:
        next_value = ([_observe_value(item, self._notify) for item in value]
                      if isinstance(index, slice) else _observe_value(value, self._notify))
        if _plain_state_value(self[index]) == _plain_state_value(next_value):
            return
        super().__setitem__(index, next_value)
        self._notify()

    def __delitem__(self, index: Any) -> None:
        super().__delitem__(index)
        self._notify()

    def append(self, value: Any) -> None:
        super().append(_observe_value(value, self._notify))
        self._notify()

    def extend(self, values: Any) -> None:
        next_values = [_observe_value(value, self._notify) for value in values]
        if next_values:
            super().extend(next_values)
            self._notify()

    def __iadd__(self, values: Any):
        self.extend(values)
        return self

    def __imul__(self, count: int):
        before = _plain_state_value(self)
        super().__imul__(count)
        if before != _plain_state_value(self):
            self._notify()
        return self

    def insert(self, index: int, value: Any) -> None:
        super().insert(index, _observe_value(value, self._notify))
        self._notify()

    def pop(self, index: int = -1) -> Any:
        value = super().pop(index)
        self._notify()
        return value

    def remove(self, value: Any) -> None:
        super().remove(value)
        self._notify()

    def clear(self) -> None:
        if self:
            super().clear()
            self._notify()

    def reverse(self) -> None:
        if len(self) > 1:
            super().reverse()
            self._notify()

    def sort(self, *args: Any, **kwargs: Any) -> None:
        before = _plain_state_value(self)
        super().sort(*args, **kwargs)
        if before != _plain_state_value(self):
            self._notify()


def _parse_query_string(query_string: str) -> Dict[str, str]:
    from urllib.parse import parse_qsl

    query: Dict[str, str] = {}
    for key, value in parse_qsl(str(query_string or ""), keep_blank_values=True):
        if key not in query:
            query[key] = value
    return query


class _EvalScopeProxy(dict):
    @classmethod
    def wrap(cls, value: Any) -> Any:
        if isinstance(value, dict):
            return cls({key: cls.wrap(item) for key, item in value.items()})
        if isinstance(value, list):
            return [cls.wrap(item) for item in value]
        return value

    def __getattr__(self, item: str) -> Any:
        try:
            return self[item]
        except KeyError as exc:
            raise AttributeError(item) from exc


class _SandboxState:
    _reserved = {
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
        "agent_session_state",
        "get_view_component",
        "_state_callback",
        "_space_keys",
        "_client_actions",
        "_route",
        "_touched_roots",
        "_removed_roots",
    }

    def __init__(
        self,
        state: Dict[str, Any],
        space_data: Optional[Dict[str, Any]],
        state_callback: Optional[Callable[[str, Any, bool], None]] = None,
        *,
        data_proxy: Optional["_SpaceDataProxy"] = None,
        db: Optional[DbFacade] = None,
        route: Optional[Dict[str, Any]] = None,
        client_actions: Optional[List[Dict[str, Any]]] = None,
        space_keys: Optional[Iterable[str]] = None,
    ):
        self.__dict__["_state_callback"] = state_callback
        if space_keys is not None:
            self.__dict__["_space_keys"] = {str(key) for key in space_keys}
        else:
            self.__dict__["_space_keys"] = set((space_data or {}).keys())
        self.__dict__["_client_actions"] = client_actions if client_actions is not None else []
        self.__dict__["_route"] = dict(route or {"path": "/", "query": {}})
        self.__dict__["_touched_roots"] = set()
        self.__dict__["_removed_roots"] = set()
        self.replace_state(state)
        if data_proxy is not None:
            self.__dict__["data"] = data_proxy
        else:
            self.__dict__["data"] = _SpaceDataProxy(space_data)
        self.__dict__["db"] = db if db is not None else DbFacade(None)

    @property
    def route(self):
        """Current page route: ``self.route.path`` / ``self.route.query``."""
        raw = self.__dict__["_route"]
        return SimpleNamespace(
            path=str(raw.get("path") or "/"),
            query=copy.deepcopy(dict(raw.get("query") or {})),
        )

    def navigate(self, path: Any, params: Optional[Dict[str, Any]] = None, replace: bool = False) -> Dict[str, Any]:
        """Ask the host to open another page of this Space.

        Navigation is a host concern: the SDK validates the target and emits a
        client action, and the host applies it to its own URL/history.
        """
        current_route = str(self.__dict__["_route"].get("path") or "/")
        try:
            target = resolve_navigation_target(current_route, str(path or ""))
        except PageRouteError as exc:
            raise ValueError(f"{exc.code}: {exc.message}") from exc
        route_path, _, query_string = target.partition("?")
        action = {
            "type": "navigate",
            "path": normalize_route(route_path),
            "query": dict(params or {}) if params else _parse_query_string(query_string),
            "replace": bool(replace),
        }
        self.__dict__["_client_actions"].append(action)
        return {"ok": True, **action}

    def back(self) -> Dict[str, Any]:
        action = {"type": "navigate", "back": True}
        self.__dict__["_client_actions"].append(action)
        return {"ok": True, **action}

    def replace(self, path: Any, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        return self.navigate(path, params, replace=True)

    def _emit(self, key: str, deleted: bool = False) -> None:
        callback = self.__dict__["_state_callback"]
        if callback and key not in self.__dict__["_space_keys"] and key not in self.data:
            value = None if deleted else _plain_state_value(self.__dict__[key])
            if not deleted:
                json.dumps(value, ensure_ascii=False, allow_nan=False)
            callback(key, copy.deepcopy(value), deleted)

    def _on_change(self, key: str, deleted: bool = False) -> None:
        """Record a page-state root as touched and forward interim streaming."""
        touched = self.__dict__["_touched_roots"]
        touched.add(key)
        if deleted:
            self.__dict__["_removed_roots"].add(key)
        self._emit(key, deleted)

    def touched_roots(self) -> List[str]:
        return sorted(self.__dict__["_touched_roots"])

    def state_diff(
        self,
        baseline: Optional[Dict[str, Any]],
        previous_space_keys: set,
    ) -> tuple[Dict[str, Any], List[str], Dict[str, Any]]:
        """Return ``(full_state, changed_roots, removed_roots)`` for this call.

        Only roots this sandbox actually observed changing are compared with the
        pre-invoke baseline, so an unchanged large root is never serialized
        twice.
        """
        final = self.export_state(previous_space_keys)
        base = baseline if isinstance(baseline, dict) else {}
        changed: Dict[str, Any] = {}
        for key in self.__dict__["_touched_roots"]:
            if key not in final:
                continue
            before = base.get(key, _MISSING)
            value = final[key]
            if before is _MISSING or before != value:
                changed[key] = value
        removed = [key for key in self.__dict__["_removed_roots"] if key not in final]
        return final, changed, removed

    def replace_state(self, state: Dict[str, Any]) -> None:
        for key in list(self.__dict__):
            if key not in self._reserved:
                self.__dict__.pop(key, None)
        for key, value in state.items():
            if key not in self._reserved:
                # Observation is always on: the runtime needs to know which
                # roots changed even when the caller does not stream interim
                # state.
                self.__dict__[key] = _observe_value(value, lambda root=key: self._on_change(root))

    def __setattr__(self, name: str, value: Any) -> None:
        if name != "data":
            if name in self._reserved or callable(value):
                self.__dict__[name] = value
                return
            next_value = _observe_value(value, lambda root=name: self._on_change(root))
            if name in self.__dict__ and _plain_state_value(self.__dict__[name]) == _plain_state_value(next_value):
                return
            self.__dict__[name] = next_value
            self._on_change(name)
            return
        if value is None:
            value = {}
        if not isinstance(value, dict):
            raise TypeError("self.data must be a JSON object")
        self.__dict__["data"].replace(value)

    def __delattr__(self, name: str) -> None:
        if name in self._reserved:
            raise AttributeError(f"Cannot delete reserved runtime attribute {name}")
        if name not in self.__dict__:
            raise AttributeError(name)
        del self.__dict__[name]
        self._on_change(name, deleted=True)

    def export_state(self, previous_space_keys: set[str]) -> Dict[str, Any]:
        excluded = self._reserved
        # Helpers and dynamically bound methods must not leak into runtime state.
        # Space data roots are deliberately NOT merged here: page state stays a
        # small projection and data changes travel through ``dataPatch``, so an
        # invoke never has to serialize the whole document.
        state = {
            key: _plain_state_value(value)
            for key, value in self.__dict__.items()
            if key not in excluded and not callable(value)
        }
        for key in previous_space_keys - set(self.data.keys()):
            state.pop(key, None)
        # Merge the roots the method actually read so the returned state is
        # self-contained for what was touched — never the whole document, which
        # only the host loads on bootstrap.
        for key, value in self.data.loaded_items():
            state[key] = _plain_state_value(value)
        return state


class _ViewComponentHandle:
    def __init__(
        self,
        component_id: str,
        component_name: Optional[str],
        attributes: Optional[Dict[str, Any]],
        state_ref: _SandboxState,
        runtime_context: Optional[Dict[str, Any]] = None,
        child_component_ids: Optional[List[str]] = None,
        exists: bool = True,
    ) -> None:
        self._component_id = component_id
        self._component_name = component_name or ""
        self._attributes = dict(attributes or {})
        self._state_ref = state_ref
        self._runtime_context = copy.deepcopy(dict(runtime_context or {}))
        self._child_component_ids = list(child_component_ids or [])
        self._exists = exists
        self._loading = False

    @classmethod
    def missing(cls, component_id: str, state_ref: _SandboxState) -> "_ViewComponentHandle":
        return cls(
            component_id=component_id,
            component_name="",
            attributes={},
            state_ref=state_ref,
            exists=False,
        )

    @property
    def exists(self) -> bool:
        return self._exists

    @property
    def id(self) -> str:
        return self._component_id

    @property
    def component_name(self) -> str:
        return self._component_name

    @property
    def model_key(self) -> str:
        return ""

    @property
    def attributes(self) -> Dict[str, Any]:
        return copy.deepcopy(self._attributes)

    @property
    def text(self) -> Any:
        if "text" in self._runtime_context:
            return copy.deepcopy(self._runtime_context["text"])
        return copy.deepcopy(self._attributes.get("text"))

    @property
    def input_context(self) -> Any:
        if "input_context" not in self._runtime_context:
            return None
        return copy.deepcopy(self._runtime_context.get("input_context"))

    @property
    def child_component_ids(self) -> List[str]:
        return list(self._child_component_ids)

    @property
    def is_disabled(self) -> bool:
        return bool(self._runtime_context.get("is_disabled", False))

    @property
    def is_executing(self) -> bool:
        return bool(self._runtime_context.get("is_executing", False))

    @property
    def last_request_id(self) -> str:
        return str(self._runtime_context.get("last_request_id") or "")

    @property
    def value(self) -> Any:
        if "input_context" in self._runtime_context:
            return self.input_context
        return copy.deepcopy(self._attributes.get("value"))

    @property
    def state(self) -> Dict[str, Any]:
        return {
            "exists": self._exists,
            "loading": self._loading,
            "component_id": self._component_id,
            "component_name": self._component_name,
            "attributes": copy.deepcopy(self._attributes),
            "text": self.text,
            "input_context": self.input_context,
            "child_component_ids": self.child_component_ids,
            "is_disabled": self.is_disabled,
            "is_executing": self.is_executing,
            "last_request_id": self.last_request_id,
        }

    def get_value(self) -> Any:
        return self.value

    def focus(self) -> bool:
        return self._exists

    def set_loading(self, is_loading: bool = True) -> bool:
        self._loading = bool(is_loading)
        return self._loading

    def __bool__(self) -> bool:
        if not self._exists:
            return False
        if "input_context" in self._runtime_context:
            return bool(self.input_context)
        raw_value = self.value
        if raw_value is None:
            return True
        return bool(raw_value)

    def __getattr__(self, item: str) -> Any:
        if item in self._runtime_context:
            return copy.deepcopy(self._runtime_context[item])
        if item in self._attributes:
            return copy.deepcopy(self._attributes[item])
        raise AttributeError(f"View component handle has no attribute '{item}'")

    def __repr__(self) -> str:
        return (
            f"_ViewComponentHandle(id={self._component_id!r}, "
            f"component_name={self._component_name!r}, exists={self._exists!r})"
        )

    def __str__(self) -> str:
        if self.input_context is not None:
            return str(self.input_context)
        if self.text not in (None, ""):
            return str(self.text)
        if self._exists and self._component_id:
            return self._component_id
        return self.__repr__()


class MCSExecutionRuntime:

    def __init__(
        self,
        fallback_manager: ServiceFallbackManager,
        snapshot_repo: SnapshotRepository,
        skill_executor: Optional[Callable[[SkillInvocationPayload, Dict[str, Any]], Dict[str, Any]]] = None,
        mcp_executor: Optional[Callable[[McpInvocationPayload, Dict[str, Any]], Dict[str, Any]]] = None,
        agent_session_executor: Optional[Callable[[AgentSessionInvocationPayload, Dict[str, Any]], Dict[str, Any]]] = None,
        agent_session_state_executor: Optional[Callable[[str], Dict[str, Any]]] = None,
        capabilities: Any = None,
        engine: Optional[str] = None,
        compat_imports: Optional[bool] = None,
    ):
        self.fallback_manager = fallback_manager
        self.snapshot_repo = snapshot_repo
        self.memory_state = {}
        # Per-snapshot page-state revision; bumped only when a patch commits.
        self._state_versions: Dict[str, int] = {}
        self.skill_executor = skill_executor or self._unsupported_skill_executor
        self.mcp_executor = mcp_executor or self._unsupported_mcp_executor
        self.agent_session_executor = agent_session_executor or self._unsupported_agent_session_executor
        self.agent_session_state_executor = agent_session_state_executor or self._unsupported_agent_session_state_executor
        # Host capability ports (``None`` = unconfigured: every port fails with
        # CAPABILITY_UNAVAILABLE).  Built by the host from MCL_CAP_* env vars.
        self.capabilities = capabilities
        self.compat_imports = (
            bool(compat_imports)
            if compat_imports is not None
            else str(os.getenv("MCL_CAP_COMPAT_IMPORTS", "0")).strip().lower() in {"1", "true", "yes", "on"}
        )
        # Structured execution engine: ``compiled`` (closure program) or
        # ``tree`` (the reference interpreter).  Resolved per invoke so tests
        # and the benchmark can switch without rebuilding the runtime.
        self.engine = str(engine or os.getenv("MCL_EXEC_ENGINE", "tree") or "tree").strip().lower()
        self._last_engine = "legacy"
        self._last_flow_compile_ms = 0.0
        # 缓存区：所有读写均在 self._lock 内完成（RLock 可重入，嵌套 call_mcs 安全）
        self._lock = RLock()
        self._method_index_cache: Dict[str, Dict[str, Any]] = {}
        self._namespace_methods_cache: Dict[tuple, Dict[str, Any]] = {}
        self._compile_cache: "OrderedDict[str, Any]" = OrderedDict()
        self._compile_cache_max = 256
        self._flow_program_cache: "OrderedDict[str, Any]" = OrderedDict()
        self._flow_program_cache_max = 512
        self._view_registry_cache: "OrderedDict[tuple, Dict[str, _ViewComponentHandle]]" = OrderedDict()
        self._view_registry_cache_max = 128
        self._cache_stats: Dict[str, int] = {
            "compile_hits": 0,
            "compile_misses": 0,
            "method_index_hits": 0,
            "flow_program_hits": 0,
            "flow_program_misses": 0,
            "view_registry_hits": 0,
            "view_registry_misses": 0,
        }

    @property
    def cache_stats(self) -> Dict[str, int]:
        with self._lock:
            return dict(self._cache_stats)

    @staticmethod
    def _snapshot_id(snapshot: Any) -> str:
        return str(getattr(snapshot, "snapshot_id", "") or "")

    @staticmethod
    def _stable_json_fingerprint(value: Dict[str, Any]) -> str:
        # 稳定序列化：键排序 + 固定分隔符；不可序列化值兜底 str()，保证同值同指纹、绝不抛错
        return json.dumps(
            value,
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
            default=str,
        )

    def _get_method_index(self, snapshot: Any) -> Dict[tuple, Any]:
        """per-snapshot 方法索引：(namespace, route, 方法名) -> IR 方法。

        Runtime V2 keeps page and service methods in separate namespaces; the
        same bare name may exist in both without one shadowing the other.
        """
        if not snapshot or not snapshot.executable_artifacts:
            return {}
        snapshot_id = self._snapshot_id(snapshot)
        if snapshot_id:
            with self._lock:
                cached = self._method_index_cache.get(snapshot_id)
                if cached is not None:
                    self._cache_stats["method_index_hits"] += 1
                    return cached
        index: Dict[tuple, Any] = {}
        for item in (snapshot.executable_artifacts or {}).get("methods", []) or []:
            if hasattr(item, "method_name"):
                method_name = str(item.method_name or "").strip()
                namespace = str(getattr(item, "namespace", "") or MethodNamespace.SERVICE.value)
                route = str(getattr(item, "route", "") or "")
            else:
                method_name = str((item or {}).get("method_name") or "").strip()
                namespace = str((item or {}).get("namespace") or MethodNamespace.SERVICE.value)
                route = str((item or {}).get("route") or "")
            if not method_name:
                continue
            if namespace == MethodNamespace.PAGE.value:
                normalized_route = _normalize_route_or_entry(route)
                index[(namespace, normalized_route, method_name)] = item
                # Keep the page method reachable for callers that do not pass a
                # route yet (page artifact inspection, old snapshots).
                index.setdefault((namespace, "", method_name), item)
            else:
                index[(namespace, "", method_name)] = item
        if snapshot_id:
            with self._lock:
                self._method_index_cache[snapshot_id] = index
        return index

    def _find_method_ir(
        self,
        snapshot,
        method_name: str,
        namespace: str = MethodNamespace.SERVICE.value,
        route: str = "",
    ) -> Optional[ExecutionIRMethod]:
        if not snapshot or not snapshot.executable_artifacts:
            return None
        index = self._get_method_index(snapshot)
        if not index:
            return None
        name = str(method_name or "").strip()
        if namespace == MethodNamespace.PAGE.value:
            normalized_route = _normalize_route_or_entry(route)
            found = index.get((namespace, normalized_route, name))
            if found is None:
                found = index.get((namespace, "", name))
            return found
        return index.get((MethodNamespace.SERVICE.value, "", name))

    def _namespace_methods(
        self,
        snapshot,
        namespace: str = MethodNamespace.SERVICE.value,
        route: str = "",
    ) -> Dict[str, Any]:
        """All callable names in one namespace (for nested `self.x` dispatch)."""
        index = self._get_method_index(snapshot)
        normalized_route = _normalize_route_or_entry(route)
        cache_key = (self._snapshot_id(snapshot), namespace, normalized_route)
        with self._lock:
            cached = self._namespace_methods_cache.get(cache_key)
        if cached is not None:
            return cached
        result: Dict[str, Any] = {}
        if namespace == MethodNamespace.PAGE.value:
            normalized_route = _normalize_route_or_entry(route)
            for (item_namespace, item_route, name), item in index.items():
                if item_namespace != namespace:
                    continue
                if item_route in ("", normalized_route):
                    result.setdefault(name, item)
            with self._lock:
                self._namespace_methods_cache[cache_key] = result
            return result
        for (item_namespace, _item_route, name), item in index.items():
            if item_namespace == MethodNamespace.SERVICE.value:
                result[name] = item
        with self._lock:
            self._namespace_methods_cache[cache_key] = result
        return result

    def invalidate_method_cache(self, snapshot_id: str) -> None:
        """Drop every cached method index for one snapshot.

        Hosts that merge a routed page's methods into a shared Space snapshot
        (instead of saving a page-specific snapshot) mutate the snapshot in
        place, so both the namespace index and the per-route callable table
        must be rebuilt on the next lookup.
        """
        identifier = str(snapshot_id or "")
        if not identifier:
            return
        with self._lock:
            self._method_index_cache.pop(identifier, None)
            for key in [item for item in self._namespace_methods_cache if item[0] == identifier]:
                self._namespace_methods_cache.pop(key, None)

    def _method_exists_in_other_namespace(
        self,
        snapshot,
        method_name: str,
        namespace: str,
        route: str,
    ) -> Optional[str]:
        other = (
            MethodNamespace.SERVICE.value
            if namespace == MethodNamespace.PAGE.value
            else MethodNamespace.PAGE.value
        )
        if self._find_method_ir(snapshot, method_name, other, route) is not None:
            return other
        return None

    def _get_flow_program(self, structured_ir: Optional[Dict[str, Any]]) -> Any:
        """Compile the closed IR into closures once per distinct method body.

        The key is the IR content, not the snapshot id: recompiling a Space
        produces the same body and reuses the program, while a source edit
        naturally misses.  The cache is bounded so a long-lived host cannot
        accumulate programs for arbitrary historical snapshots.
        """

        if not structured_ir:
            raise InterpretationError("MCS-FLOW-001", "方法没有结构化执行 IR")
        key = hashlib.sha1(
            json.dumps(structured_ir, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str).encode("utf-8")
        ).hexdigest()
        with self._lock:
            cached = self._flow_program_cache.get(key)
            if cached is not None:
                self._flow_program_cache.move_to_end(key)
                self._cache_stats["flow_program_hits"] += 1
                return cached
        program = compile_program(structured_ir)
        with self._lock:
            self._flow_program_cache[key] = program
            self._flow_program_cache.move_to_end(key)
            while len(self._flow_program_cache) > self._flow_program_cache_max:
                self._flow_program_cache.popitem(last=False)
            self._cache_stats["flow_program_misses"] += 1
        return program

    def _get_compiled_method(self, wrapped_code: str) -> Any:
        """编译缓存：sha1(重写后代码) 为键的有界 LRU，避免高频/嵌套调用重复 exec 编译。"""
        code_key = hashlib.sha1(wrapped_code.encode("utf-8")).hexdigest()
        with self._lock:
            cached = self._compile_cache.get(code_key)
            if cached is not None:
                self._compile_cache.move_to_end(code_key)
                self._cache_stats["compile_hits"] += 1
                return cached
        code_obj = compile(wrapped_code, "<mcl_method>", "exec")
        with self._lock:
            self._compile_cache[code_key] = code_obj
            self._compile_cache.move_to_end(code_key)
            while len(self._compile_cache) > self._compile_cache_max:
                self._compile_cache.popitem(last=False)
        self._cache_stats["compile_misses"] += 1
        return code_obj

    def _get_view_registry(
        self,
        snapshot: Any,
        state_ref: _SandboxState,
        execution_context: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, "_ViewComponentHandle"]:
        """视图注册表缓存：键 = (snapshot_id, component_context_map 稳定指纹)。
        _ViewComponentHandle 只读 _runtime_context/_attributes 且均为构造期深拷贝，
        不读 state_ref，故跨调用复用安全；指纹变化即重建。"""
        snapshot_id = self._snapshot_id(snapshot)
        component_context_map = execution_context.get("component_context_map", {}) if execution_context else {}
        if not isinstance(component_context_map, dict):
            component_context_map = {}
        fingerprint = self._stable_json_fingerprint(component_context_map)
        # A host may execute a routed page method against a shared Space
        # snapshot; the method's components then live in that page's artifact.
        # The cache key must include it so two routed pages with the same
        # component ids never share a registry.
        page_view = execution_context.get("page_view_snapshot") if execution_context else None
        page_view_key = getattr(page_view, "snapshot_id", "") if page_view is not None else ""
        cache_key = (snapshot_id, fingerprint, str(page_view_key or ""))
        if snapshot_id:
            with self._lock:
                cached = self._view_registry_cache.get(cache_key)
                if cached is not None:
                    self._view_registry_cache.move_to_end(cache_key)
                    self._cache_stats["view_registry_hits"] += 1
                    return cached
        registry = self._build_view_registry(snapshot, state_ref, execution_context)
        if snapshot_id:
            with self._lock:
                self._view_registry_cache[cache_key] = registry
                self._view_registry_cache.move_to_end(cache_key)
                while len(self._view_registry_cache) > self._view_registry_cache_max:
                    self._view_registry_cache.popitem(last=False)
        self._cache_stats["view_registry_misses"] += 1
        return registry

    def execute(
        self,
        snapshot_id: str,
        method_name: str,
        args: Dict[str, Any],
        space_data: Optional[Dict[str, Any]] = None,
        execution_context: Optional[Dict[str, Any]] = None,
        state_callback: Optional[Callable[[str, Any, bool], None]] = None,
        state_seed: Optional[Dict[str, Any]] = None,
        *,
        full_space_data: bool = False,
        data_store: Optional[DataStorePort] = None,
        root_keys: Optional[Iterable[Any]] = None,
        root_loader: Optional[Callable[[str], Any]] = None,
        route: Optional[Dict[str, Any]] = None,
        namespace: str = MethodNamespace.SERVICE.value,
        is_current: Optional[Callable[[], bool]] = None,
    ) -> ExecuteResponse:
        trace_id = uuid.uuid4().hex
        fallback_actions = []
        runtime_execution_context = dict(execution_context or {})
        runtime_execution_context["_client_actions"] = []
        runtime_execution_context.setdefault("_record_changes", [])
        runtime_execution_context.setdefault("_touched_collections", set())
        if data_store is not None:
            runtime_execution_context["data_store"] = data_store
        route_payload = dict(route or {"path": "/", "query": {}})
        page_route = _normalize_route_or_entry(route_payload.get("path") or "/")
        runtime_execution_context["route"] = route_payload

        if method_name == "get_state":
            with self._lock:
                return ExecuteResponse(
                    is_success=True,
                    return_data=dict(self.memory_state.get(snapshot_id, {})),
                    namespace=namespace,
                    route=page_route,
                )

        # Get snapshot
        snapshot = self.snapshot_repo.get(snapshot_id)
        if not snapshot:
            snapshot = self.snapshot_repo.get_latest_success()

        state = dict(state_seed) if state_seed is not None else dict(self.memory_state.get(snapshot_id, {}))
        current_space_data = dict(space_data or {})
        budget = ExecutionBudget(
            max_steps=_env_int("MCL_EXEC_MAX_STEPS", 200_000),
            max_depth=_env_int("MCL_EXEC_MAX_DEPTH", 32),
            deadline_ms=_env_int("MCL_EXEC_TIMEOUT_MS", 30_000),
            cancel_event=runtime_execution_context.get("cancel_event"),
        )

        try:
            outcome = self._invoke_method(
                snapshot,
                snapshot_id,
                method_name,
                args,
                state,
                current_space_data,
                runtime_execution_context,
                state_callback,
                full_space_data=full_space_data,
                root_keys=root_keys,
                root_loader=root_loader,
                namespace=namespace,
                page_route=page_route,
                budget=budget,
            )
        except MethodLookupError as e:
            category = (
                ErrorCategory.CONTRACT_ERROR
                if str(e.code).startswith(("METHOD_", "PAGE_", "CONTRACT_", "SNAPSHOT_"))
                else ErrorCategory.RUNTIME_ERROR
            )
            return ExecuteResponse(
                is_success=False,
                structured_error=ServiceErrorObject(
                    error_code=e.code,
                    error_category=category,
                    error_message=e.message,
                    is_retryable=False,
                    suggested_action=(
                        "Use mcs.<name> for a service method and self.<name> for a page method"
                        if e.code == "METHOD_NAMESPACE_MISMATCH"
                        else "Check the method name, route and runtime mode"
                    ),
                    request_trace_id=trace_id,
                ),
                namespace=namespace,
                route=page_route,
            )
        except (DataStoreError, DataQueryError) as e:
            error_code = getattr(e, "code", "DATA_STORE_ERROR")
            return ExecuteResponse(
                is_success=False,
                structured_error=ServiceErrorObject(
                    error_code=error_code,
                    error_category=ErrorCategory.RUNTIME_ERROR,
                    error_message=str(e),
                    is_retryable=error_code == "CONFLICT",
                    suggested_action="Reload the record and retry with its latest version",
                    request_trace_id=trace_id,
                ),
                client_actions=list(runtime_execution_context["_client_actions"]),
                record_changes=[change.model_dump() for change in runtime_execution_context["_record_changes"]],
                touched_collections=sorted(runtime_execution_context["_touched_collections"]),
                namespace=namespace,
                route=page_route,
            )
        except (InterpretationError, ExecutionControlError) as e:
            return ExecuteResponse(
                is_success=False,
                structured_error=ServiceErrorObject(
                    error_code=e.code,
                    error_category=ErrorCategory.RUNTIME_ERROR,
                    error_message=e.message,
                    is_retryable=e.code in {"EXECUTION_TIMEOUT"},
                    suggested_action="Check the method body and the runtime budget",
                    request_trace_id=trace_id,
                    details={"traceback": list(getattr(e, "frames", []) or [])},
                ),
                namespace=namespace,
                route=page_route,
            )
        except RuntimeError as e:
            error_code = str(getattr(e, "code", "") or ("METHOD_NOT_FOUND" if str(e) == "Method not found" else "EXEC-001"))
            error_category = ErrorCategory.CONTRACT_ERROR if error_code == "METHOD_NOT_FOUND" else ErrorCategory.RUNTIME_ERROR
            return ExecuteResponse(
                is_success=False,
                structured_error=ServiceErrorObject(
                    error_code=error_code,
                    error_category=error_category,
                    error_message=str(getattr(e, "message", "") or str(e)),
                    is_retryable=False,
                    suggested_action="Check the target method and retry",
                    request_trace_id=trace_id,
                ),
                namespace=namespace,
                route=page_route,
            )
        except Exception as e:
            logger.warning("Space method execution failed: %s", e)
            error_obj = self.fallback_manager.create_service_error_fallback(trace_id, str(e))
            return ExecuteResponse(is_success=False, structured_error=error_obj, namespace=namespace, route=page_route)

        # Commit the page state only when this invocation still belongs to the
        # live generation of the route.  A superseded (late) response must not
        # overwrite the state a newer page reset installed.
        stale = False
        commit = state_seed is None
        if commit and is_current is not None:
            try:
                commit = bool(is_current())
            except Exception:  # pragma: no cover - defensive
                commit = True
            stale = not commit
        state_patch = dict(outcome.state_patch)
        state_removed = list(outcome.state_removed)
        if commit:
            with self._lock:
                self.memory_state[snapshot_id] = outcome.state
                if state_patch or state_removed:
                    self._state_versions[snapshot_id] = self._state_versions.get(snapshot_id, 0) + 1
        state_version = self._state_versions.get(snapshot_id, 0)
        return ExecuteResponse(
            is_success=True,
            return_data=outcome.state,
            method_return_data=outcome.result,
            state_patch=state_patch,
            state_removed_keys=state_removed,
            state_version=state_version,
            stale=stale,
            space_data=outcome.data,
            space_data_patch=dict(outcome.changed),
            removed_roots=list(outcome.removed),
            record_changes=[change.model_dump() for change in outcome.record_changes],
            touched_collections=list(outcome.touched_collections),
            is_data_dirty=outcome.is_dirty,
            client_actions=list(runtime_execution_context["_client_actions"]),
            namespace=outcome.namespace,
            route=outcome.route or page_route,
            execution_mode=outcome.execution_mode,
            legacy_reason=outcome.legacy_reason,
            engine=str((outcome.timings or {}).get("engine") or "legacy"),
            timings=dict(outcome.timings or {}),
            fallback_actions=fallback_actions,
        )

    def _invoke_method(
        self,
        snapshot,
        snapshot_id: str,
        method_name: str,
        args: Dict[str, Any],
        state_seed: Optional[Dict[str, Any]],
        space_data_seed: Optional[Dict[str, Any]],
        execution_context: Dict[str, Any],
        state_callback: Optional[Callable[[str, Any, bool], None]] = None,
        *,
        full_space_data: bool = True,
        data_proxy: Optional["_SpaceDataProxy"] = None,
        root_keys: Optional[Iterable[Any]] = None,
        root_loader: Optional[Callable[[str], Any]] = None,
        namespace: str = MethodNamespace.SERVICE.value,
        page_route: str = "/",
        shared_state: Optional["_SandboxState"] = None,
        budget: Optional[ExecutionBudget] = None,
    ) -> _SpaceDataOutcome:
        budget = budget or ExecutionBudget(cancel_event=execution_context.get("cancel_event"))
        normalized_route = _normalize_route_or_entry(page_route)
        method_name, args = self._resolve_method_invocation(
            snapshot, method_name, args, state_seed or {}, namespace, normalized_route
        )
        method_ir = self._find_method_ir(snapshot, method_name, namespace, normalized_route)
        if method_ir is None:
            raise self._missing_method_error(snapshot, method_name, namespace, normalized_route)
        if not method_ir.flow_steps and not method_ir.structured_ir:
            raise MethodLookupError(
                "METHOD_NOT_FOUND",
                f"方法 {method_name} 没有可执行的流程代码",
            )
        execution_mode = str(getattr(method_ir, "execution_mode", ExecutionMode.LEGACY.value) or ExecutionMode.LEGACY.value)
        legacy_reason = ""
        if execution_mode == ExecutionMode.UNSUPPORTED.value:
            reasons = "; ".join(str(item.get("message") or "") for item in method_ir.unsupported_reasons or [])
            raise MethodLookupError(
                "METHOD_SYNTAX_UNSUPPORTED",
                f"方法 {method_name} 使用了结构化运行时暂不支持的语法: {reasons or 'unknown'}",
            )
        if execution_mode == ExecutionMode.LEGACY.value and method_ir.unsupported_reasons:
            legacy_reason = "; ".join(str(item.get("message") or "") for item in method_ir.unsupported_reasons)

        shared = shared_state is not None
        if shared:
            self_obj = shared_state
            proxy = self_obj.data
            record_changes: List[DataRecordChange] = execution_context.setdefault("_record_changes", [])
            touched_collections = execution_context.setdefault("_touched_collections", set())
        else:
            # ``data_proxy`` is a dict subclass: an empty document is falsy, so
            # it must be checked against None to keep the proxy shared with the
            # calling frame.
            proxy = data_proxy if data_proxy is not None else _SpaceDataProxy(
                space_data_seed or {},
                root_keys=root_keys,
                root_loader=root_loader,
            )
            record_changes = execution_context.setdefault("_record_changes", [])
            touched_collections = execution_context.setdefault("_touched_collections", set())
            db_facade = DbFacade(
                execution_context.get("data_store"),
                change_sink=record_changes,
                touched_collections=touched_collections,
            )
            self_obj = _SandboxState(
                state_seed or {},
                None,
                state_callback,
                data_proxy=proxy,
                db=db_facade,
                route=execution_context.get("route"),
                client_actions=execution_context.get("_client_actions"),
                space_keys=proxy.keys(),
            )
        previous_space_keys = set(proxy.keys())
        baseline_state = dict(state_seed or {}) if not shared else {}
        current_methods = self._namespace_methods(snapshot, namespace, normalized_route)
        request_ctx, request_ctx_payload = self._build_request_context(
            snapshot_id,
            method_name,
            execution_context,
        )

        def nested_call(
            target_name: str,
            positional: tuple,
            keyword_args: Dict[str, Any],
            target_namespace: str,
        ) -> Any:
            target_ir = self._find_method_ir(snapshot, target_name, target_namespace, normalized_route)
            if target_ir is None and target_namespace == MethodNamespace.PAGE.value:
                target_ir = self._find_method_ir(snapshot, target_name, target_namespace, "")
            if target_ir is None:
                raise self._missing_method_error(snapshot, target_name, target_namespace, normalized_route)
            bound_args = self._bind_call_arguments(target_ir, positional, keyword_args)
            budget.enter_call()
            try:
                if target_namespace == MethodNamespace.PAGE.value:
                    nested = self._invoke_method(
                        snapshot,
                        snapshot_id,
                        target_name,
                        bound_args,
                        None,
                        None,
                        execution_context,
                        state_callback,
                        full_space_data=False,
                        data_proxy=proxy,
                        namespace=target_namespace,
                        page_route=normalized_route,
                        shared_state=self_obj,
                        budget=budget,
                    )
                else:
                    nested = self._invoke_method(
                        snapshot,
                        snapshot_id,
                        target_name,
                        bound_args,
                        self._page_state_seed(self_obj, target_ir),
                        None,
                        execution_context,
                        state_callback,
                        full_space_data=False,
                        data_proxy=proxy,
                        namespace=target_namespace,
                        page_route=normalized_route,
                        budget=budget,
                    )
                return nested.result
            finally:
                budget.leave_call()

        def call_mcs(service_method_name: str, *service_args: Any, **service_kwargs: Any):
            return nested_call(
                str(service_method_name),
                service_args,
                service_kwargs,
                MethodNamespace.SERVICE.value,
            )

        def execute_skill(**payload: Any):
            trace_id = uuid.uuid4().hex
            try:
                request = SkillInvocationPayload(**payload)
                result = self.skill_executor(request, {**request_ctx_payload, "trace_id": trace_id})
                safe_result = dict(result or {})
                client_actions = safe_result.pop("client_actions", [])
                if isinstance(client_actions, list):
                    execution_context.setdefault("_client_actions", []).extend(
                        action for action in client_actions if isinstance(action, dict)
                    )
                return safe_result
            except Exception as exc:
                return SkillExecutionResult(
                    stderr=str(exc),
                    exit_code=1,
                    trace_id=trace_id,
                ).model_dump()

        def call_mcp(**payload: Any):
            trace_id = uuid.uuid4().hex
            try:
                request = McpInvocationPayload(**payload)
                result = self.mcp_executor(request, {**request_ctx_payload, "trace_id": trace_id})
                safe_result = dict(result or {})
                client_actions = safe_result.pop("client_actions", [])
                if isinstance(client_actions, list):
                    execution_context.setdefault("_client_actions", []).extend(
                        action for action in client_actions if isinstance(action, dict)
                    )
                return safe_result
            except Exception as exc:
                return {
                    "ok": False,
                    "content": None,
                    "structured_content": None,
                    "error": {"code": "MCP_CALL_FAILED", "message": str(exc), "retryable": False},
                    "meta": {
                        "server_name": str(payload.get("server_name") or ""),
                        "tool_name": str(payload.get("tool_name") or ""),
                        "trace_id": trace_id,
                    },
                }

        def invoke_self_method(target_method_name: str, *nested_args: Any, **nested_kwargs: Any):
            return nested_call(
                str(target_method_name),
                nested_args,
                nested_kwargs,
                namespace,
            )

        view_registry = self._get_view_registry(snapshot, self_obj, execution_context)

        def get_view_component(component_id: str) -> _ViewComponentHandle:
            component_key = str(component_id or "").strip()
            if not component_key:
                return _ViewComponentHandle.missing("", self_obj)
            handle = view_registry.get(component_key)
            # 存在性判断用 is not None,不能用真值:handle 的 __bool__ 在 input_context 为
            # 空字符串/空数组等假值时返回 False,会把真实存在的组件误判为 missing。
            if handle is not None:
                return handle
            if component_key in self_obj.__dict__:
                return _ViewComponentHandle(
                    component_id=component_key,
                    component_name="state_proxy",
                    attributes={"id": component_key},
                    state_ref=self_obj,
                    runtime_context={"input_context": copy.deepcopy(self_obj.__dict__.get(component_key))},
                    exists=True,
                )
            logger.warning("View component not found in runtime registry: %s", component_key)
            return _ViewComponentHandle.missing(component_key, self_obj)

        def trigger_agent_session(**payload: Any):
            request, error = parse_agent_session_call(payload)
            if error is not None or request is None:
                return error
            trace_id = uuid.uuid4().hex
            call_context = {
                **request_ctx_payload,
                "trace_id": trace_id,
                # The host uses this box to report ``agentSessionTouched`` back
                # to the Space UI after the triggered turn touched history.
                # Keep the same dict object so host mutations remain visible.
                "agent_session_box": execution_context.get("agent_session_box"),
                "execution_lock_key": execution_context.get("execution_lock_key"),
                "model_config_id": execution_context.get("model_config_id") or "",
                "task_id": execution_context.get("task_id") or "",
                "initiator_session_id": execution_context.get("initiator_session_id") or "",
                "_pending_space_data": self_obj.data.to_plain_dict(),
                "_pending_space_data_dirty": self_obj.data.is_dirty,
            }
            try:
                raw_result = self.agent_session_executor(request, call_context)
            except Exception as exc:
                return agent_session_result(
                    success=False,
                    mode=request.mode,
                    error_code="agent_run_failed",
                    error_message=str(exc),
                )
            result = dict(raw_result or {})
            detached = bool(result.pop("_agent_session_detached", False))
            reloaded = result.pop("_reloaded_space_data", None)
            if detached:
                if isinstance(reloaded, dict):
                    self_obj.data.adopt(reloaded)
                self_obj.data.begin_overlay_tracking()
            public = agent_session_result(
                success=bool(result.get("success")),
                mode=str(result.get("mode") or request.mode),
                session_id=str(result.get("session_id") or ""),
                model_id=str(result.get("model_id") or ""),
                is_new_session=bool(result.get("is_new_session")),
                assistant_message=str(result.get("assistant_message") or ""),
                error_code=str(result.get("error_code") or ""),
                error_message=str(result.get("error_message") or ""),
            )
            return public

        def agent_session_state(**payload: Any):
            session_id, error = parse_agent_session_state_call(payload)
            if error is not None or session_id is None:
                return error
            try:
                raw = self.agent_session_state_executor(session_id)
            except Exception as exc:  # noqa: BLE001 - stable error contract for the page
                return agent_session_state_result(
                    success=False,
                    session_id=session_id,
                    error_code="agent_state_failed",
                    error_message=str(exc),
                )
            result = dict(raw or {})
            return agent_session_state_result(
                success=bool(result.get("success")),
                session_id=str(result.get("session_id") or session_id),
                status=str(result.get("status") or "unknown"),
                assistant_message=str(result.get("assistant_message") or ""),
                error_code=str(result.get("error_code") or ""),
                error_message=str(result.get("error_message") or ""),
            )

        self_obj.call = call_mcs
        self_obj.execute_skill = execute_skill
        self_obj.call_mcp = call_mcp
        self_obj.trigger_agent_session = trigger_agent_session
        self_obj.agent_session_state = agent_session_state
        self_obj.get_view_component = get_view_component
        for available_method_name in current_methods:
            setattr(
                self_obj,
                available_method_name,
                lambda *nested_args, __method_name=available_method_name, **nested_kwargs:
                    invoke_self_method(__method_name, *nested_args, **nested_kwargs),
            )

        run_started = time.perf_counter()
        self._last_engine = "legacy"
        self._last_flow_compile_ms = 0.0
        try:
            if execution_mode == ExecutionMode.STRUCTURED.value and method_ir.structured_ir:
                result = self._run_structured(
                    method_ir,
                    args,
                    self_obj,
                    request_ctx,
                    call_mcs,
                    budget,
                    invocation_context={
                        **request_ctx_payload,
                        "method_name": method_name,
                        "namespace": namespace,
                    },
                )
            else:
                result = self._run_legacy(
                    method_ir,
                    args,
                    self_obj,
                    request_ctx,
                    call_mcs,
                    current_methods,
                )
        except (InterpretationError, ExecutionControlError) as exc:
            frame = {
                "namespace": namespace,
                "method": method_name,
                "line": int(getattr(exc, "line", 0) or 0),
                "op": "",
            }
            frames = list(getattr(exc, "frames", []) or [])
            if not frames or frames[0].get("method") != method_name:
                exc.frames = [frame] + frames
            raise
        method_run_ms = round((time.perf_counter() - run_started) * 1000.0, 3)
        engine_used = str(getattr(self, "_last_engine", "legacy") or "legacy")
        flow_compile_ms = float(getattr(self, "_last_flow_compile_ms", 0.0) or 0.0)
        max_result_bytes = _env_int("MCL_EXEC_MAX_RESULT_BYTES", 8_000_000)
        if max_result_bytes > 0 and _bounded_json_size(result, max_result_bytes) > max_result_bytes:
            raise InterpretationError(
                "RESULT_TOO_LARGE",
                f"方法返回值超过上限 {max_result_bytes} 字节",
            )

        is_nested = budget.depth > 0
        if is_nested and not shared:
            # Nested service frames only return their method value; their page
            # state is isolated and never propagated, so the full projection
            # (which can be large) is not materialised.
            updated_state: Dict[str, Any] = {}
        else:
            updated_state = self_obj.export_state(previous_space_keys)
        changes = self_obj.data.changes()
        overlay_keys = self_obj.data.overlay_keys()
        if overlay_keys is not None and overlay_keys:
            # Only edits made after the agent turn detached are persisted.
            allowed = set(overlay_keys)
            changes = SpaceDataChanges(
                {key: value for key, value in changes.changed.items() if key in allowed},
                [key for key in changes.removed if key in allowed],
            )
        agent_box = execution_context.get("agent_session_box")
        if isinstance(agent_box, dict) and overlay_keys is not None:
            agent_box["overlay_keys"] = overlay_keys
        if shared or is_nested:
            state_patch: Dict[str, Any] = {}
            state_removed: List[str] = []
        else:
            _final_state, state_patch, state_removed = self_obj.state_diff(baseline_state, previous_space_keys)
            for key, value in changes.changed.items():
                state_patch[key] = value
            for key in changes.removed:
                if key not in state_patch and key not in state_removed:
                    state_removed.append(key)
            if overlay_keys is not None:
                allowed = set(overlay_keys)
                state_patch = {key: value for key, value in state_patch.items() if key in allowed}
                state_removed = [key for key in state_removed if key in allowed]
        max_patch_bytes = _env_int("MCL_EXEC_MAX_PATCH_BYTES", 8_000_000)
        if max_patch_bytes > 0:
            patch_size = _bounded_json_size(state_patch, max_patch_bytes) + _bounded_json_size(changes.changed, max_patch_bytes)
            if patch_size > max_patch_bytes:
                raise InterpretationError(
                    "STATE_PATCH_TOO_LARGE",
                    f"状态补丁超过上限 {max_patch_bytes} 字节",
                )
        return _SpaceDataOutcome(
            state=updated_state,
            result=result,
            data=self_obj.data.to_plain_dict() if full_space_data else None,
            changed=changes.changed,
            removed=changes.removed,
            record_changes=list(record_changes),
            touched_collections=sorted(touched_collections),
            state_patch=state_patch,
            state_removed=state_removed,
            execution_mode=execution_mode,
            legacy_reason=legacy_reason,
            namespace=namespace,
            route=normalized_route,
            timings={
                "method_run_ms": method_run_ms,
                "interpreter_steps": int(getattr(budget, "steps", 0) or 0),
                "io_calls": int(getattr(budget, "io_calls", 0) or 0),
                "engine": engine_used,
                "flow_compile_ms": flow_compile_ms,
            },
        )

    def _run_structured(
        self,
        method_ir: ExecutionIRMethod,
        args: Dict[str, Any],
        self_obj: "_SandboxState",
        request_ctx: Any,
        call_mcs: Callable[..., Any],
        budget: ExecutionBudget,
        invocation_context: Optional[Dict[str, Any]] = None,
    ) -> Any:
        started = time.perf_counter()
        capability_bindings: Dict[str, Any] = {}
        facade_modules: Dict[str, Any] = {}
        extra_builtins: Dict[str, Any] = {}
        extra_exceptions: Dict[str, Any] = {}
        if self.capabilities is not None:
            invocation = self.capabilities.invocation(
                budget,
                invocation_context or {},
                compat_imports=self.compat_imports,
            )
            capability_bindings = dict(invocation.bindings or {})
            facade_modules = dict(invocation.facade_modules or {})
            extra_builtins = dict(invocation.extra_builtins or {})
            extra_exceptions = dict(invocation.extra_exceptions or {})
        modules = _capability_modules()
        modules.update(facade_modules)
        bindings = Bindings(
            globals={
                "self": self_obj,
                "db": self_obj.db,
                "ctx": request_ctx,
                "mcs": _ServiceBridge(call_mcs, self_obj),
            },
            modules=modules,
            capabilities=capability_bindings,
            extra_builtins=extra_builtins,
            extra_exceptions=extra_exceptions,
            run_awaitable=run_awaitable,
        )
        inputs = {name: None for name in (method_ir.input_contract or {})}
        inputs.update(args or {})
        engine = str(self.engine or "compiled").strip().lower()
        if engine == "tree":
            interpreter: Any = FlowInterpreter(
                bindings,
                budget,
                method_name=str(method_ir.method_name or ""),
                namespace=str(method_ir.namespace or ""),
            )
            self._last_engine = "tree"
            self._last_flow_compile_ms = 0.0
            return interpreter.run(method_ir.structured_ir or {}, inputs)

        program = self._get_flow_program(method_ir.structured_ir)
        self._last_engine = "compiled"
        self._last_flow_compile_ms = round((time.perf_counter() - started) * 1000.0, 3)
        interpreter = CompiledFlowInterpreter(
            bindings,
            budget,
            method_name=str(method_ir.method_name or ""),
            namespace=str(method_ir.namespace or ""),
            program=program,
        )
        return interpreter.run(method_ir.structured_ir or {}, inputs)

    def _run_legacy(
        self,
        method_ir: ExecutionIRMethod,
        args: Dict[str, Any],
        self_obj: "_SandboxState",
        request_ctx: Any,
        call_mcs: Callable[..., Any],
        current_methods: Dict[str, Any],
    ) -> Any:
        code = str((method_ir.flow_steps or [{}])[0].get("code") or "pass")
        code = self._rewrite_service_calls(code)
        code = self._rewrite_local_self_method_awaits(code, list(current_methods.keys()))
        wrapped_code = self._wrap_method_code(code)
        compiled_method = self._get_compiled_method(wrapped_code)
        exec_globals = {
            "__mcs_call__": call_mcs,
            # Host bridges rewritten by ``_rewrite_service_calls`` must be
            # callable from legacy methods too, not only from the structured
            # interpreter bindings.
            "__mcs_execute_skill__": self_obj.execute_skill,
            "__mcs_call_mcp__": self_obj.call_mcp,
            "__mcs_trigger_agent_session__": self_obj.trigger_agent_session,
            "__mcs_agent_session_state__": self_obj.agent_session_state,
            "float": float,
            "int": int,
            "str": str,
            "ValueError": ValueError,
            "ctx": request_ctx,
            "self": self_obj,
            "db": self_obj.db,
        }
        declared_input_bindings = {
            input_name: None
            for input_name in list((method_ir.input_contract or {}).keys())
        }
        exec_globals.update(declared_input_bindings)
        exec_globals.update(args or {})
        exec(compiled_method, exec_globals, exec_globals)
        return self._resolve_method_result(exec_globals["__mcl_method__"]())

    @staticmethod
    def _bind_call_arguments(
        method_ir: ExecutionIRMethod,
        positional: tuple,
        keyword_args: Dict[str, Any],
    ) -> Dict[str, Any]:
        input_contract = getattr(method_ir, "input_contract", None) or {}
        input_arg_names = list(input_contract.keys())
        if len(positional) > len(input_arg_names):
            raise TypeError(
                f"method invocation received too many positional arguments for `{method_ir.method_name}`"
            )
        resolved = dict(keyword_args or {})
        for index, arg_value in enumerate(positional):
            arg_name = input_arg_names[index]
            if arg_name in resolved:
                raise TypeError(
                    f"method invocation got multiple values for argument `{arg_name}`"
                )
            resolved[arg_name] = arg_value
        return resolved

    @staticmethod
    def _page_state_seed(self_obj: "_SandboxState", method_ir: ExecutionIRMethod) -> Dict[str, Any]:
        """Only the page-state roots a service method actually reads."""
        seed: Dict[str, Any] = {}
        for name in getattr(method_ir, "page_state_reads", None) or []:
            try:
                seed[str(name)] = getattr(self_obj, str(name))
            except AttributeError:
                continue
        return seed

    def _missing_method_error(
        self,
        snapshot: Any,
        method_name: str,
        namespace: str,
        page_route: str,
    ) -> MethodLookupError:
        other = self._method_exists_in_other_namespace(snapshot, method_name, namespace, page_route)
        if other == MethodNamespace.SERVICE.value:
            return MethodLookupError(
                "METHOD_NAMESPACE_MISMATCH",
                f"`{method_name}` 是服务方法，页面里请用 mcs.{method_name}(...) 调用",
            )
        if other == MethodNamespace.PAGE.value:
            return MethodLookupError(
                "METHOD_NAMESPACE_MISMATCH",
                f"`{method_name}` 是页面方法，请用 self.{method_name}(...) 调用",
            )
        scope = f"路由 {page_route} 的页面命名空间" if namespace == MethodNamespace.PAGE.value else "服务命名空间"
        return MethodLookupError("METHOD_NOT_FOUND", f"{scope}里没有方法 `{method_name}`")

    def _resolve_method_invocation(
        self,
        snapshot: Any,
        method_name: str,
        args: Dict[str, Any],
        state_seed: Dict[str, Any],
        namespace: str = MethodNamespace.SERVICE.value,
        page_route: str = "/",
    ) -> tuple[str, Dict[str, Any]]:
        raw_method_name = str(method_name or "").strip()
        if not raw_method_name or self._find_method_ir(snapshot, raw_method_name, namespace, page_route):
            return raw_method_name, args
        normalized_method_name = self._normalize_event_binding_expression(raw_method_name)
        try:
            parsed = ast.parse(normalized_method_name, mode="eval")
        except SyntaxError:
            return raw_method_name, args
        call_node = parsed.body
        if not isinstance(call_node, ast.Call):
            return raw_method_name, args
        target_method_name = self._resolve_call_target_name(call_node.func)
        if not target_method_name:
            return raw_method_name, args
        method_ir = self._find_method_ir(snapshot, target_method_name, namespace, page_route)
        if not method_ir:
            return raw_method_name, args
        input_arg_names = list((method_ir.input_contract or {}).keys())
        if len(call_node.args) > len(input_arg_names):
            raise TypeError(
                f"MCL event binding received too many positional arguments for `{target_method_name}`"
            )
        eval_locals = {
            **{key: _EvalScopeProxy.wrap(value) for key, value in dict(args or {}).items()},
            **{key: _EvalScopeProxy.wrap(value) for key, value in dict(state_seed or {}).items()},
            "self": _EvalScopeProxy.wrap(state_seed or {}),
            "True": True,
            "False": False,
            "None": None,
        }
        resolved_args = dict(args or {})
        for index, arg_node in enumerate(call_node.args):
            if index >= len(input_arg_names):
                break
            resolved_args[input_arg_names[index]] = self._evaluate_invocation_expression(
                normalized_method_name,
                arg_node,
                eval_locals,
            )
        for keyword in call_node.keywords:
            if keyword.arg is None:
                raise TypeError("MCL event binding does not support **kwargs expansion")
            resolved_args[str(keyword.arg)] = self._evaluate_invocation_expression(
                normalized_method_name,
                keyword.value,
                eval_locals,
            )
        return target_method_name, resolved_args

    def _normalize_event_binding_expression(self, expression: str) -> str:
        """Convert MCL ``$path`` references to Python-safe path expressions.

        The conversion is deliberately lexical: dollar signs inside quoted
        string literals remain untouched, while ``$contact.id`` and
        ``$self.contact`` become ``contact.id`` and ``self.contact`` for the
        existing restricted AST/eval pipeline.
        """
        output: list[str] = []
        index = 0
        quote: Optional[str] = None
        escaped = False
        while index < len(expression):
            char = expression[index]
            if quote:
                output.append(char)
                if char == quote and not escaped:
                    quote = None
                escaped = char == "\\" and not escaped
                index += 1
                continue
            if char in "'\"":
                quote = char
                escaped = False
                output.append(char)
                index += 1
                continue
            if char == "$" and index + 1 < len(expression):
                next_char = expression[index + 1]
                if next_char.isalpha() or next_char == "_":
                    index += 1
                    continue
            output.append(char)
            index += 1
        return "".join(output)

    def _resolve_call_target_name(self, func_node: ast.AST) -> Optional[str]:
        if isinstance(func_node, ast.Name):
            return str(func_node.id or "").strip() or None
        if isinstance(func_node, ast.Attribute):
            if isinstance(func_node.value, ast.Name) and func_node.value.id == "self":
                return str(func_node.attr or "").strip() or None
        return None

    def _evaluate_invocation_expression(
        self,
        raw_method_name: str,
        expression_node: ast.AST,
        eval_locals: Dict[str, Any],
    ) -> Any:
        expression_code = ast.get_source_segment(raw_method_name, expression_node)
        if not expression_code:
            raise ValueError(f"Unable to resolve event binding expression in `{raw_method_name}`")
        normalized = str(expression_code).strip()
        if normalized.startswith("$self."):
            normalized = "self." + normalized[6:]
        elif normalized.startswith("$"):
            normalized = normalized[1:]
        return eval(normalized, {"__builtins__": {}}, eval_locals)

    def _rewrite_service_calls(self, code: str) -> str:
        code = re.sub(
            r"(?:await\s+)?mcs\.trigger_agent_session\(",
            "__mcs_trigger_agent_session__(",
            code,
        )
        code = re.sub(
            r"\bawait\s+self\.trigger_agent_session\(",
            "self.trigger_agent_session(",
            code,
        )
        code = re.sub(
            r"(?:await\s+)?mcs\.agent_session_state\(",
            "__mcs_agent_session_state__(",
            code,
        )
        code = re.sub(
            r"\bawait\s+self\.agent_session_state\(",
            "self.agent_session_state(",
            code,
        )
        code = re.sub(
            r"(?:await\s+)?mcs\.call_mcp\(",
            "__mcs_call_mcp__(",
            code,
        )
        code = re.sub(
            r"\bawait\s+self\.call_mcp\(",
            "self.call_mcp(",
            code,
        )
        code = re.sub(
            r"(?:await\s+)?mcs\.execute_skill\(",
            "__mcs_execute_skill__(",
            code,
        )
        code = re.sub(
            r"(?:await\s+)?mcs\.([a-zA-Z_]\w*)\(",
            lambda match: f'__mcs_call__("{match.group(1)}", ',
            code,
        )
        return re.sub(
            r"\b([a-zA-Z_]\w*)\.class\b",
            lambda match: f'getattr({match.group(1)}, "class")',
            code,
        )

    def _rewrite_local_self_method_awaits(self, code: str, method_names: List[str]) -> str:
        if not method_names:
            return code
        escaped_method_names = "|".join(sorted((re.escape(name) for name in method_names), key=len, reverse=True))
        if not escaped_method_names:
            return code
        pattern = re.compile(rf"\bawait\s+self\.({escaped_method_names})\s*\(")
        return pattern.sub(lambda match: f"self.{match.group(1)}(", code)

    def _wrap_method_code(self, code: str) -> str:
        indented = textwrap.indent(code, "    ")
        return f"async def __mcl_method__():\n{indented}\n"

    def _resolve_method_result(self, result: Any) -> Any:
        return run_awaitable(result)

    def _build_request_context(
        self,
        snapshot_id: str,
        method_name: str,
        execution_context: Dict[str, Any],
    ) -> tuple[SimpleNamespace, Dict[str, Any]]:
        payload = {
            "caller": execution_context.get("caller", "system"),
            "now": datetime.now(timezone.utc).isoformat(),
            "trace_id": execution_context.get("trace_id") or uuid.uuid4().hex,
            "space_id": execution_context.get("space_id"),
            "current_component_id": execution_context.get("current_component_id"),
            "originated_from_user_gesture": execution_context.get("originated_from_user_gesture") is True,
            "snapshot_id": snapshot_id,
            "method_name": method_name,
            "method_access": execution_context.get("method_access"),
            "cancel_event": execution_context.get("cancel_event"),
        }
        return SimpleNamespace(**payload), payload

    def _build_view_registry(
        self,
        snapshot: Any,
        state_ref: _SandboxState,
        execution_context: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, "_ViewComponentHandle"]:
        registry: Dict[str, "_ViewComponentHandle"] = {}
        component_context_map = execution_context.get("component_context_map", {}) if execution_context else {}
        if not isinstance(component_context_map, dict):
            component_context_map = {}
        sources: List[Any] = []
        page_view = execution_context.get("page_view_snapshot") if execution_context else None
        if page_view is not None:
            # A routed page method runs against the shared Space snapshot so it
            # can call MCS methods and see the same data, but its components
            # belong to the page artifact. Prefer that view, then fall back.
            sources.append(page_view)
        sources.append(snapshot)
        for source in sources:
            render_artifacts = getattr(source, "render_artifacts", None)
            view_ir_root = getattr(render_artifacts, "view_ir_root", None) if render_artifacts else None
            if view_ir_root:
                self._register_view_ir_nodes(view_ir_root, registry, state_ref, component_context_map)
                if registry:
                    return registry

            ir_root = getattr(source, "ir_node", None)
            if ir_root:
                self._register_ir_nodes(ir_root, registry, state_ref, component_context_map)
                if registry:
                    return registry

            ast_root = getattr(source, "ast_node", None)
            if not ast_root:
                continue
            view_node = next((child for child in ast_root.children if child.node_type == "view"), None)
            if not view_node:
                continue

            self._register_ast_nodes(view_node, registry, state_ref, component_context_map)
            if registry:
                return registry
        return registry

    def _register_view_ir_nodes(
        self,
        node: Any,
        registry: Dict[str, _ViewComponentHandle],
        state_ref: _SandboxState,
        component_context_map: Dict[str, Any],
    ) -> None:
        if getattr(node, "node_kind", None) == "component":
            attributes = dict(getattr(node, "static_attributes", {}) or {})
            component_id = str(attributes.get("id") or "").strip()
            if component_id:
                registry[component_id] = _ViewComponentHandle(
                    component_id=component_id,
                    component_name=str(getattr(node, "component_name", "") or ""),
                    attributes=attributes,
                    state_ref=state_ref,
                    runtime_context=self._resolve_component_runtime_context(component_id, component_context_map),
                    child_component_ids=self._collect_child_component_ids(node, "node_kind", "static_attributes"),
                )
        for child in getattr(node, "children", []) or []:
            self._register_view_ir_nodes(child, registry, state_ref, component_context_map)

    def _register_ir_nodes(
        self,
        node: Any,
        registry: Dict[str, _ViewComponentHandle],
        state_ref: _SandboxState,
        component_context_map: Dict[str, Any],
    ) -> None:
        if getattr(node, "node_type", None) == "component":
            attributes = dict(getattr(node, "attributes", {}) or {})
            component_id = str(attributes.get("id") or "").strip()
            if component_id:
                registry[component_id] = _ViewComponentHandle(
                    component_id=component_id,
                    component_name=str(getattr(node, "component_name", "") or ""),
                    attributes=attributes,
                    state_ref=state_ref,
                    runtime_context=self._resolve_component_runtime_context(component_id, component_context_map),
                    child_component_ids=self._collect_child_component_ids(node, "node_type", "attributes"),
                )
        for child in getattr(node, "children", []) or []:
            self._register_ir_nodes(child, registry, state_ref, component_context_map)

    def _register_ast_nodes(
        self,
        node: Any,
        registry: Dict[str, _ViewComponentHandle],
        state_ref: _SandboxState,
        component_context_map: Dict[str, Any],
    ) -> None:
        for child in getattr(node, "children", []) or []:
            if getattr(child, "node_type", None) != "component":
                self._register_ast_nodes(child, registry, state_ref, component_context_map)
                continue
            properties = getattr(child, "properties", {}) or {}
            attributes = dict(properties.get("attributes") or {})
            if "id" in properties:
                attributes.setdefault("id", properties["id"])
            if "class" in properties:
                attributes.setdefault("class", properties["class"])
            component_id = str(properties.get("id") or "").strip()
            if component_id:
                registry[component_id] = _ViewComponentHandle(
                    component_id=component_id,
                    component_name=str(properties.get("componentName") or ""),
                    attributes=attributes,
                    state_ref=state_ref,
                    runtime_context=self._resolve_component_runtime_context(component_id, component_context_map),
                    child_component_ids=self._collect_child_component_ids(child, "node_type", "properties"),
                )
            self._register_ast_nodes(child, registry, state_ref, component_context_map)

    def _collect_child_component_ids(
        self,
        node: Any,
        kind_attr: str,
        attrs_attr: str,
    ) -> List[str]:
        child_ids: List[str] = []
        for child in getattr(node, "children", []) or []:
            if str(getattr(child, kind_attr, "")) != "component":
                continue
            raw_attrs = getattr(child, attrs_attr, {}) or {}
            if attrs_attr == "properties":
                component_id = str(raw_attrs.get("id") or "").strip()
            else:
                component_id = str(dict(raw_attrs).get("id") or "").strip()
            if component_id:
                child_ids.append(component_id)
        return child_ids

    def _resolve_component_runtime_context(
        self,
        component_id: str,
        component_context_map: Dict[str, Any],
    ) -> Dict[str, Any]:
        runtime_context = component_context_map.get(component_id, {})
        if isinstance(runtime_context, dict):
            return dict(runtime_context)
        return {}

    def _unsupported_skill_executor(
        self,
        payload: SkillInvocationPayload,
        context: Dict[str, Any],
    ) -> Dict[str, Any]:
        return SkillExecutionResult(
            stderr="Skill execution gateway is not configured",
            exit_code=1,
            trace_id=context.get("trace_id"),
        ).model_dump()

    def _unsupported_agent_session_executor(
        self,
        payload: AgentSessionInvocationPayload,
        context: Dict[str, Any],
    ) -> Dict[str, Any]:
        del context
        return agent_session_result(
            success=False,
            mode=payload.mode,
            error_code="agent_unavailable",
            error_message="Agent session gateway is not configured",
        )

    def _unsupported_agent_session_state_executor(self, session_id: str) -> Dict[str, Any]:
        return agent_session_state_result(
            success=False,
            session_id=session_id,
            error_code="agent_unavailable",
            error_message="Agent session gateway is not configured",
        )

    def _unsupported_mcp_executor(
        self,
        payload: McpInvocationPayload,
        context: Dict[str, Any],
    ) -> Dict[str, Any]:
        return {
            "ok": False,
            "content": None,
            "structured_content": None,
            "error": {"code": "MCP_CALL_FAILED", "message": "MCP execution gateway is not configured", "retryable": False},
            "meta": {"server_name": payload.server_name, "tool_name": payload.tool_name, "trace_id": context.get("trace_id")},
        }
