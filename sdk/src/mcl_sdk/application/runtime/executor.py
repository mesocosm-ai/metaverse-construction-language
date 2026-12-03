import ast
import asyncio
import copy
import hashlib
import inspect
import json
import logging
import re
import textwrap
import uuid
from collections import OrderedDict
from datetime import datetime, timezone
from threading import RLock, Thread
from types import SimpleNamespace
from typing import Callable, Dict, Any, Iterable, List, Optional, Set
from mcl_sdk.model import BaseModel, Field
from ...domain.contract.fallback import FallbackAction, FallbackStage, FallbackCategory, FallbackImpactScope
from ...domain.contract.error import ServiceErrorObject, ErrorCategory
from ...domain.contract.schema import ExecutionIRMethod
from ...domain.contract.data import (
    DataQueryError,
    DataRecordChange,
    DataStoreError,
)
from ...domain.contract.pages import PageRouteError, normalize_route, resolve_navigation_target
from .datastore import DataStorePort, DbFacade
from ...domain.contract.skill import (
    AgentSessionInvocationPayload,
    McpInvocationPayload,
    SkillExecutionResult,
    SkillInvocationPayload,
    agent_session_result,
    parse_agent_session_call,
)
from ...infrastructure.repository.snapshot_repo import SnapshotRepository

logger = logging.getLogger(__name__)

_MISSING = object()


class _SpaceDataOutcome:
    """What one method invocation did to ``self.data`` and ``db``."""

    __slots__ = ("state", "result", "data", "changed", "removed", "record_changes", "touched_collections")

    def __init__(
        self,
        state: Dict[str, Any],
        result: Any,
        data: Optional[Dict[str, Any]],
        changed: Dict[str, Any],
        removed: List[str],
        record_changes: List[DataRecordChange],
        touched_collections: List[str],
    ) -> None:
        self.state = state
        self.result = result
        self.data = data
        self.changed = changed
        self.removed = removed
        self.record_changes = record_changes
        self.touched_collections = touched_collections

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
        name = str(key)
        if name not in self._snapshots:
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
        return [str(key) for key in self._overlay_keys]

    def adopt(self, next_data: Optional[Dict[str, Any]]) -> None:
        """Replace the document as a new baseline without counting it as an edit."""
        self.replace(next_data)

    def replace(self, next_data: Optional[Dict[str, Any]]) -> None:
        clean_data = copy.deepcopy(dict(next_data or {}))
        before = dict(dict.items(self))
        super().clear()
        super().update(clean_data)
        self._root_keys = {str(key) for key in dict.keys(self)}
        self._snapshots = {}
        self._explicit_dirty = set()
        for key, value in clean_data.items():
            if key not in before:
                self._snapshots[key] = _MISSING
                self._explicit_dirty.add(key)
            elif before[key] != value:
                self._snapshots[key] = before[key]
                self._explicit_dirty.add(key)
        for key in set(before) - set(clean_data):
            self._snapshots[key] = before[key]
            self._explicit_dirty.add(key)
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
        for key in list(dict.keys(self)):
            self._touch(key)
        super().clear()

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
        "get_view_component",
        "_state_callback",
        "_space_keys",
        "_client_actions",
        "_route",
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

    def replace_state(self, state: Dict[str, Any]) -> None:
        for key in list(self.__dict__):
            if key not in self._reserved:
                self.__dict__.pop(key, None)
        for key, value in state.items():
            if key not in self._reserved:
                self.__dict__[key] = (_observe_value(value, lambda root=key: self._emit(root))
                                      if self.__dict__["_state_callback"] else value)

    def __setattr__(self, name: str, value: Any) -> None:
        if name != "data":
            if name in self._reserved or callable(value):
                self.__dict__[name] = value
                return
            if not self.__dict__["_state_callback"]:
                self.__dict__[name] = value
                return
            next_value = _observe_value(value, lambda root=name: self._emit(root))
            if name in self.__dict__ and _plain_state_value(self.__dict__[name]) == _plain_state_value(next_value):
                return
            self.__dict__[name] = next_value
            self._emit(name)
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
        self._emit(name, deleted=True)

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
    ):
        self.fallback_manager = fallback_manager
        self.snapshot_repo = snapshot_repo
        self.memory_state = {}
        self.skill_executor = skill_executor or self._unsupported_skill_executor
        self.mcp_executor = mcp_executor or self._unsupported_mcp_executor
        self.agent_session_executor = agent_session_executor or self._unsupported_agent_session_executor
        # 缓存区：所有读写均在 self._lock 内完成（RLock 可重入，嵌套 call_mcs 安全）
        self._lock = RLock()
        self._method_index_cache: Dict[str, Dict[str, Any]] = {}
        self._compile_cache: "OrderedDict[str, Any]" = OrderedDict()
        self._compile_cache_max = 256
        self._view_registry_cache: "OrderedDict[tuple, Dict[str, _ViewComponentHandle]]" = OrderedDict()
        self._view_registry_cache_max = 128
        self._cache_stats: Dict[str, int] = {
            "compile_hits": 0,
            "compile_misses": 0,
            "method_index_hits": 0,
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

    def _get_method_index(self, snapshot: Any) -> Dict[str, Any]:
        """per-snapshot 方法索引：{方法名: IR方法}，替代 _find_method_ir 的线性扫描。"""
        if not snapshot or not snapshot.executable_artifacts:
            return {}
        snapshot_id = self._snapshot_id(snapshot)
        if snapshot_id:
            with self._lock:
                cached = self._method_index_cache.get(snapshot_id)
                if cached is not None:
                    self._cache_stats["method_index_hits"] += 1
                    return cached
        index: Dict[str, Any] = {}
        for item in (snapshot.executable_artifacts or {}).get("methods", []) or []:
            method_name = str(
                item.method_name if hasattr(item, "method_name") else item.get("method_name") or ""
            ).strip()
            if method_name:
                index[method_name] = item
        if snapshot_id:
            with self._lock:
                self._method_index_cache[snapshot_id] = index
        return index

    def _find_method_ir(self, snapshot, method_name: str) -> Optional[ExecutionIRMethod]:
        if not snapshot or not snapshot.executable_artifacts:
            return None
        index = self._get_method_index(snapshot)
        if not index:
            return None
        return index.get(str(method_name or "").strip())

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
        cache_key = (snapshot_id, fingerprint)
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
    ) -> ExecuteResponse:
        trace_id = uuid.uuid4().hex
        fallback_actions = []
        runtime_execution_context = dict(execution_context or {})
        runtime_execution_context["_client_actions"] = []
        runtime_execution_context.setdefault("_record_changes", [])
        runtime_execution_context.setdefault("_touched_collections", set())
        if data_store is not None:
            runtime_execution_context["data_store"] = data_store
        if route is not None:
            runtime_execution_context["route"] = dict(route)

        if method_name == "get_state":
            with self._lock:
                return ExecuteResponse(
                    is_success=True,
                    return_data=dict(self.memory_state.get(snapshot_id, {})),
                )
            
        # Get snapshot
        snapshot = self.snapshot_repo.get(snapshot_id)
        if not snapshot:
            snapshot = self.snapshot_repo.get_latest_success()
            
        if not snapshot or not snapshot.executable_artifacts:
            # Fallback to local python evaluation based on state if it's the calculator demo logic
            # This is a hack for the demo to run dynamically constructed flowCode
            pass

        state = dict(state_seed) if state_seed is not None else self.memory_state.get(snapshot_id, {})
        current_space_data = dict(space_data or {})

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
            )
            if state_seed is None:
                with self._lock:
                    self.memory_state[snapshot_id] = outcome.state
            return ExecuteResponse(
                is_success=True,
                return_data=outcome.state,
                method_return_data=outcome.result,
                space_data=outcome.data,
                space_data_patch=dict(outcome.changed),
                removed_roots=list(outcome.removed),
                record_changes=[change.model_dump() for change in outcome.record_changes],
                touched_collections=list(outcome.touched_collections),
                is_data_dirty=outcome.is_dirty,
                client_actions=list(runtime_execution_context["_client_actions"]),
            )
        except (DataStoreError, DataQueryError) as e:
            error_code = getattr(e, "code", "DATA_STORE_ERROR")
            details = getattr(e, "details", {}) or {}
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
            )
        except RuntimeError as e:
            error_code = "METHOD_NOT_FOUND" if str(e) == "Method not found" else "EXEC-001"
            error_category = ErrorCategory.CONTRACT_ERROR if error_code == "METHOD_NOT_FOUND" else ErrorCategory.RUNTIME_ERROR
            return ExecuteResponse(
                is_success=False,
                structured_error=ServiceErrorObject(
                    error_code=error_code,
                    error_category=error_category,
                    error_message=str(e),
                    is_retryable=False,
                    suggested_action="Check the target method and retry",
                    request_trace_id=trace_id,
                ),
            )
        except Exception as e:
            logger.warning("Space method execution failed: %s", e)
            error_obj = self.fallback_manager.create_service_error_fallback(trace_id, str(e))
            return ExecuteResponse(is_success=False, structured_error=error_obj)

        return ExecuteResponse(is_success=True, return_data=state, fallback_actions=fallback_actions)

    def _invoke_method(
        self,
        snapshot,
        snapshot_id: str,
        method_name: str,
        args: Dict[str, Any],
        state_seed: Dict[str, Any],
        space_data_seed: Dict[str, Any],
        execution_context: Dict[str, Any],
        state_callback: Optional[Callable[[str, Any, bool], None]] = None,
        *,
        full_space_data: bool = True,
        data_proxy: Optional["_SpaceDataProxy"] = None,
        root_keys: Optional[Iterable[Any]] = None,
        root_loader: Optional[Callable[[str], Any]] = None,
    ) -> _SpaceDataOutcome:
        method_name, args = self._resolve_method_invocation(snapshot, method_name, args, state_seed)
        method_ir = self._find_method_ir(snapshot, method_name)
        if not method_ir or not method_ir.flow_steps:
            raise RuntimeError("Method not found")

        method_def_map = self._get_method_index(snapshot)
        method_names = list(method_def_map.keys())
        code = self._rewrite_service_calls(method_ir.flow_steps[0]["code"])
        code = self._rewrite_local_self_method_awaits(code, method_names)
        wrapped_code = self._wrap_method_code(code)
        compiled_method = self._get_compiled_method(wrapped_code)
        overlaid_proxy = data_proxy is not None
        proxy = data_proxy or _SpaceDataProxy(
            space_data_seed,
            root_keys=root_keys,
            root_loader=root_loader,
        )
        previous_space_keys = set(proxy.keys())
        record_changes: List[DataRecordChange] = execution_context.setdefault("_record_changes", [])
        touched_collections = execution_context.setdefault("_touched_collections", set())
        db_facade = DbFacade(
            execution_context.get("data_store"),
            change_sink=record_changes,
            touched_collections=touched_collections,
        )
        self_obj = _SandboxState(
            state_seed,
            None,
            state_callback,
            data_proxy=proxy,
            db=db_facade,
            route=execution_context.get("route"),
            client_actions=execution_context.get("_client_actions"),
            space_keys=proxy.keys(),
        )
        request_ctx, request_ctx_payload = self._build_request_context(
            snapshot_id,
            method_name,
            execution_context,
        )

        def call_mcs(service_method_name: str, **service_args):
            nested = self._invoke_method(
                snapshot,
                snapshot_id,
                service_method_name,
                service_args,
                self_obj.export_state(set(self_obj.data.keys())),
                dict(self_obj.data.to_plain_dict()),
                execution_context,
                state_callback,
                full_space_data=True,
            )
            sync_nested_state(nested.state, nested.data or {})
            return nested.result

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

        def sync_nested_state(next_state: Dict[str, Any], next_space_data: Dict[str, Any]) -> None:
            reserved_attrs = {
                "data",
                "call",
                "execute_skill",
                "call_mcp",
                "trigger_agent_session",
                "get_view_component",
                *method_names,
                "_state_callback",
                "_space_keys",
            }
            for attr_name in list(self_obj.__dict__.keys()):
                if attr_name in reserved_attrs:
                    continue
                self_obj.__dict__.pop(attr_name, None)
            for attr_name, attr_value in next_state.items():
                if attr_name in reserved_attrs or attr_name == "data":
                    continue
                copied_value = copy.deepcopy(attr_value)
                self_obj.__dict__[attr_name] = (
                    _observe_value(copied_value, lambda root=attr_name: self_obj._emit(root))
                    if state_callback else copied_value
                )
            self_obj.data.replace(next_space_data)

        def invoke_self_method(target_method_name: str, *nested_args: Any, **nested_kwargs: Any):
            method_meta = method_def_map.get(target_method_name)
            input_contract = (
                method_meta.input_contract
                if hasattr(method_meta, "input_contract")
                else (method_meta.get("input_contract", {}) if isinstance(method_meta, dict) else {})
            )
            input_arg_names = list((input_contract or {}).keys())
            if len(nested_args) > len(input_arg_names):
                raise TypeError(
                    f"MCL script method invocation received too many positional arguments for `{target_method_name}`"
                )
            resolved_kwargs = dict(nested_kwargs)
            for index, arg_value in enumerate(nested_args):
                arg_name = input_arg_names[index]
                if arg_name in resolved_kwargs:
                    raise TypeError(
                        f"MCL script method invocation got multiple values for argument `{arg_name}`"
                    )
                resolved_kwargs[arg_name] = arg_value
            nested_state_seed = self_obj.export_state(set(self_obj.data.keys()))
            nested = self._invoke_method(
                snapshot,
                snapshot_id,
                target_method_name,
                resolved_kwargs,
                nested_state_seed,
                dict(self_obj.data.to_plain_dict()),
                execution_context,
                state_callback,
                full_space_data=True,
            )
            sync_nested_state(nested.state, nested.data or {})
            return nested.result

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

        self_obj.call = call_mcs
        self_obj.execute_skill = execute_skill
        self_obj.call_mcp = call_mcp
        self_obj.trigger_agent_session = trigger_agent_session
        self_obj.get_view_component = get_view_component
        for available_method_name in method_names:
            setattr(
                self_obj,
                available_method_name,
                lambda *nested_args, __method_name=available_method_name, **nested_kwargs:
                    invoke_self_method(__method_name, *nested_args, **nested_kwargs),
            )

        exec_globals = {
            "__mcs_call__": call_mcs,
            "__mcs_execute_skill__": execute_skill,
            "__mcs_call_mcp__": call_mcp,
            "__mcs_trigger_agent_session__": trigger_agent_session,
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
        result = self._resolve_method_result(exec_globals["__mcl_method__"]())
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
        return _SpaceDataOutcome(
            state=updated_state,
            result=result,
            data=self_obj.data.to_plain_dict() if full_space_data else None,
            changed=changes.changed,
            removed=changes.removed,
            record_changes=list(record_changes),
            touched_collections=sorted(touched_collections),
        )

    def _resolve_method_invocation(
        self,
        snapshot: Any,
        method_name: str,
        args: Dict[str, Any],
        state_seed: Dict[str, Any],
    ) -> tuple[str, Dict[str, Any]]:
        raw_method_name = str(method_name or "").strip()
        if not raw_method_name or self._find_method_ir(snapshot, raw_method_name):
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
        method_ir = self._find_method_ir(snapshot, target_method_name)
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
        render_artifacts = getattr(snapshot, "render_artifacts", None)
        view_ir_root = getattr(render_artifacts, "view_ir_root", None) if render_artifacts else None
        if view_ir_root:
            self._register_view_ir_nodes(view_ir_root, registry, state_ref, component_context_map)
            if registry:
                return registry

        ir_root = getattr(snapshot, "ir_node", None)
        if ir_root:
            self._register_ir_nodes(ir_root, registry, state_ref, component_context_map)
            if registry:
                return registry

        ast_root = getattr(snapshot, "ast_node", None)
        if not ast_root:
            return {}
        view_node = next((child for child in ast_root.children if child.node_type == "view"), None)
        if not view_node:
            return {}

        self._register_ast_nodes(view_node, registry, state_ref, component_context_map)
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
