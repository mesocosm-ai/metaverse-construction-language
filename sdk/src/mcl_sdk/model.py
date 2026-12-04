"""Model layer for the MCL SDK.

The SDK ships and runs in places where no third-party wheels can be installed:
the host plugin starts the reference host from its own package, and a hardened
Python interpreter (the one the desktop host bundles) refuses to load
unsigned extension modules such as ``pydantic_core``. This module therefore
provides the small, frozen part of the pydantic surface the SDK actually uses —
declared fields with defaults, ``model_dump``, after-validators and
``ConfigDict`` — with the standard library only.

Deliberate limits, all of which the SDK already respects:

* no type coercion on construction. The host parses JSON, whose values already
  carry the right types; a wrong type surfaces where it is used.
* unknown constructor fields are ignored unless ``model_config["extra"]`` is
  ``"forbid"``, in which case construction fails.
* validators run after the fields are set and may mutate the instance.
"""

from __future__ import annotations

import copy
import datetime as _datetime
import enum
import inspect as _inspect
from typing import Any, ClassVar, Dict, Iterable, List, Mapping, Tuple

_UNSET = object()


class FieldInfo:
    """Declared field metadata produced by :func:`Field`."""

    __slots__ = ("default", "default_factory", "alias", "annotation")

    def __init__(self, default: Any = _UNSET, *, default_factory: Any = None, alias: str | None = None) -> None:
        self.default = default
        self.default_factory = default_factory
        self.alias = alias
        self.annotation: Any = Any


def Field(default: Any = _UNSET, *, default_factory: Any = None, alias: str | None = None, **_ignored: Any) -> Any:
    """Declare one field's default, default factory or alias."""
    return FieldInfo(default, default_factory=default_factory, alias=alias)


def ConfigDict(**options: Any) -> Dict[str, Any]:
    """Return a plain model configuration mapping."""
    return dict(options)


def model_validator(*, mode: str = "after"):  # noqa: D401 - decorator factory
    """Mark a method as a model validator (``mode="after"`` is the only mode)."""

    def decorate(function: Any) -> Any:
        setattr(function, "__mcl_model_validator__", mode)
        return function

    return decorate


def _dump_value(value: Any, mode: str | None, by_alias: bool, exclude_none: bool) -> Any:
    if isinstance(value, BaseModel):
        return value.model_dump(mode=mode, by_alias=by_alias, exclude_none=exclude_none)
    if isinstance(value, enum.Enum):
        return value.value
    if isinstance(value, (_datetime.datetime, _datetime.date, _datetime.time)):
        return value.isoformat()
    if isinstance(value, Mapping):
        return {key: _dump_value(item, mode, by_alias, exclude_none) for key, item in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_dump_value(item, mode, by_alias, exclude_none) for item in value]
    return value


class BaseModel:
    """Declarative record with defaults, after-validators and dict export."""

    model_config: ClassVar[Dict[str, Any]] = {}
    __fields__: ClassVar[Dict[str, FieldInfo]] = {}
    __validators__: ClassVar[Tuple[str, ...]] = ()

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        fields: Dict[str, FieldInfo] = {}
        for base in reversed(cls.__mro__):
            # Python 3.14 defers class annotations (PEP 649): the class dict no
            # longer carries a plain `__annotations__` mapping until it is
            # evaluated. `inspect.get_annotations` reads both layouts and never
            # evaluates string annotations.
            try:
                annotations = _inspect.get_annotations(base, eval_str=False)
            except (AttributeError, TypeError):
                annotations = {}
            for name, annotation in annotations.items():
                if name.startswith("_") or name == "model_config":
                    continue
                declared = base.__dict__.get(name, _UNSET)
                info = declared if isinstance(declared, FieldInfo) else FieldInfo(declared)
                info.annotation = annotation
                fields[name] = info
        cls.__fields__ = fields
        cls.__validators__ = tuple(
            name
            for base in reversed(cls.__mro__)
            for name, member in base.__dict__.items()
            if callable(member) and getattr(member, "__mcl_model_validator__", None) == "after"
        )

    def __init__(self, **values: Any) -> None:
        fields = type(self).__fields__
        aliases = {info.alias: name for name, info in fields.items() if info.alias}
        extra = type(self).model_config.get("extra", "ignore")
        for key in values:
            if key not in fields and key not in aliases and extra == "forbid":
                raise ValueError(f"{type(self).__name__} does not accept the field {key!r}")
        for name, info in fields.items():
            if name in values:
                value = values[name]
            elif info.alias is not None and info.alias in values:
                value = values[info.alias]
            elif info.default_factory is not None:
                value = info.default_factory()
            elif info.default is not _UNSET:
                value = copy.deepcopy(info.default)
            else:
                raise TypeError(f"{type(self).__name__} requires the field {name!r}")
            object.__setattr__(self, name, value)
        for validator_name in type(self).__validators__:
            getattr(self, validator_name)()

    # -- export ---------------------------------------------------------

    def model_dump(
        self,
        *,
        mode: str | None = None,
        by_alias: bool = False,
        exclude_none: bool = False,
        **_ignored: Any,
    ) -> Dict[str, Any]:
        """Return the record as a plain dict, recursing into nested models."""
        dumped: Dict[str, Any] = {}
        for name, info in type(self).__fields__.items():
            value = getattr(self, name, None)
            if exclude_none and value is None:
                continue
            key = info.alias if by_alias and info.alias else name
            dumped[key] = _dump_value(value, mode, by_alias, exclude_none)
        return dumped

    def dict(self, **kwargs: Any) -> Dict[str, Any]:  # pydantic v1 spelling
        return self.model_dump(**kwargs)

    def model_copy(self, *, update: Mapping[str, Any] | None = None) -> "BaseModel":
        clone = copy.copy(self)
        for name, value in (update or {}).items():
            object.__setattr__(clone, name, value)
        return clone

    @classmethod
    def model_validate(cls, value: Any) -> "BaseModel":
        if isinstance(value, cls):
            return value
        if isinstance(value, Mapping):
            return cls(**dict(value))
        raise TypeError(f"{cls.__name__} expects a mapping, got {type(value).__name__}")

    # -- dunder ---------------------------------------------------------

    def __eq__(self, other: Any) -> bool:
        if type(other) is not type(self):
            return NotImplemented
        return all(getattr(self, name) == getattr(other, name) for name in type(self).__fields__)

    def __repr__(self) -> str:
        body = ", ".join(f"{name}={getattr(self, name, None)!r}" for name in type(self).__fields__)
        return f"{type(self).__name__}({body})"
