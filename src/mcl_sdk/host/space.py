"""Host-agnostic Space selection, path naming, and catalog rendering.

This module is intentionally free of I/O and host imports.  A host (the file
reference host, a host/a host, or an embedding application) supplies the list
of bound Spaces as :class:`SpaceRef` values and this module decides which one a
tool call targets.

Terms
-----
``id``
    Opaque host identifier.  It is what the MCL runtime receives as
    ``workspaceId``.
``path``
    Stable, unique, filesystem-safe path name.  It is the selector exposed to
    the model and the directory name used by file-backed hosts.
"""

from __future__ import annotations

import random
import re
import unicodedata
from dataclasses import dataclass
from typing import Callable, Iterable, Sequence

MAX_SPACE_PATH_LENGTH = 64
SLUG_MAX_LENGTH = 48

_PATH_RE = re.compile(r"^[a-z0-9](?:[a-z0-9._-]{0,62}[a-z0-9])?$")
_SLUG_SEPARATOR_RE = re.compile(r"[^a-z0-9]+")
_WINDOWS_RESERVED_NAMES = {
    "con",
    "prn",
    "aux",
    "nul",
    *(f"com{index}" for index in range(1, 10)),
    *(f"lpt{index}" for index in range(1, 10)),
}


class SpaceSelectionError(ValueError):
    """A stable, model-facing Space selection failure."""

    def __init__(self, code: str, message: str, *, available: Sequence[str] = ()) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.available = tuple(available)

    def as_dict(self) -> dict:
        return {
            "code": self.code,
            "message": self.message,
            "available": list(self.available),
        }


@dataclass(frozen=True)
class SpaceRef:
    """One Space bound to the session."""

    id: str
    path: str
    name: str = ""
    description: str = ""
    root: str | None = None

    def __post_init__(self) -> None:
        if not str(self.id or "").strip():
            raise SpaceSelectionError("SPACE_PATH_INVALID", "Space id must not be empty")
        normalized = validate_space_path(self.path)
        if normalized != self.path:
            object.__setattr__(self, "path", normalized)

    @property
    def label(self) -> str:
        return self.name.strip() or self.path


@dataclass(frozen=True)
class SpaceSelection:
    """Ordered bound Spaces for one session.

    The first Space is the session's primary Space.  Validation happens at
    construction so tool calls never see a partially valid registry.
    """

    spaces: tuple[SpaceRef, ...] = ()

    def __post_init__(self) -> None:
        spaces = tuple(self.spaces)
        object.__setattr__(self, "spaces", spaces)
        _assert_unique(spaces)

    def __iter__(self):
        return iter(self.spaces)

    def __len__(self) -> int:
        return len(self.spaces)

    def __bool__(self) -> bool:
        return bool(self.spaces)

    @property
    def paths(self) -> tuple[str, ...]:
        return tuple(space.path for space in self.spaces)

    @property
    def primary(self) -> SpaceRef | None:
        return self.spaces[0] if self.spaces else None

    def by_path(self, path: str) -> SpaceRef | None:
        normalized = path.strip().casefold()
        for space in self.spaces:
            if space.path.casefold() == normalized:
                return space
        return None

    def by_id(self, space_id: str) -> SpaceRef | None:
        normalized = space_id.strip()
        for space in self.spaces:
            if space.id == normalized:
                return space
        return None


def _assert_unique(spaces: Sequence[SpaceRef]) -> None:
    paths: dict[str, SpaceRef] = {}
    ids: dict[str, SpaceRef] = {}
    for space in spaces:
        key = space.path.casefold()
        if key in paths:
            raise SpaceSelectionError(
                "SPACE_PATH_DUPLICATE",
                f"Duplicate Space path: {space.path}",
                available=tuple(item.path for item in spaces),
            )
        paths[key] = space
        if space.id in ids:
            raise SpaceSelectionError(
                "SPACE_ID_DUPLICATE",
                f"Duplicate Space id: {space.id}",
                available=tuple(item.path for item in spaces),
            )
        ids[space.id] = space


def resolve_space(selection: SpaceSelection | Sequence[SpaceRef], requested: str | None) -> SpaceRef:
    """Return the Space a tool call targets.

    ``requested`` may be a path or an opaque id.  When it is omitted, a session
    with exactly one bound Space resolves to that Space; zero or multiple bound
    Spaces raise ``SPACE_REQUIRED`` so the tool can ask the model to choose.
    """

    selection = selection if isinstance(selection, SpaceSelection) else SpaceSelection(tuple(selection))
    requested = (requested or "").strip()
    if not requested:
        if len(selection) == 1:
            return selection.spaces[0]
        if not selection:
            raise SpaceSelectionError(
                "SPACE_REQUIRED",
                "No Space is bound to this session. Bind a Space before using this tool.",
            )
        raise SpaceSelectionError(
            "SPACE_REQUIRED",
            "Multiple Spaces are bound to this session. Pass `space` with one of: "
            + ", ".join(selection.paths),
            available=selection.paths,
        )

    exact_path = next((space for space in selection.spaces if space.path == requested), None)
    if exact_path is not None:
        return exact_path
    exact_id = next((space for space in selection.spaces if space.id == requested), None)
    if exact_id is not None:
        return exact_id

    folded = requested.casefold()
    matches = [
        space
        for space in selection.spaces
        if space.path.casefold() == folded or space.id.casefold() == folded
    ]
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        raise SpaceSelectionError(
            "SPACE_AMBIGUOUS",
            f"Space selector {requested!r} matches more than one bound Space.",
            available=tuple(space.path for space in matches),
        )
    raise SpaceSelectionError(
        "SPACE_NOT_FOUND",
        f"Space {requested!r} is not bound to this session. Available: "
        + (", ".join(selection.paths) or "(none)"),
        available=selection.paths,
    )


def validate_space_path(path: str) -> str:
    """Normalize and validate one Space path name.

    Path names are stored lowercase.  They are selectors, not filesystem paths;
    hosts must never join untrusted input to a root without going through the
    registry.
    """

    raw = unicodedata.normalize("NFKC", str(path or "")).strip()
    value = raw.casefold()
    if not value:
        raise SpaceSelectionError("SPACE_PATH_INVALID", "Space path must not be empty")
    if len(value) > MAX_SPACE_PATH_LENGTH:
        raise SpaceSelectionError(
            "SPACE_PATH_INVALID",
            f"Space path must be at most {MAX_SPACE_PATH_LENGTH} characters",
        )
    if value in {".", ".."} or "/" in value or "\\" in value or "\x00" in value:
        raise SpaceSelectionError("SPACE_PATH_INVALID", f"Invalid Space path: {path!r}")
    if not _PATH_RE.fullmatch(value):
        raise SpaceSelectionError(
            "SPACE_PATH_INVALID",
            "Space path must contain only a-z, 0-9, dot, underscore and hyphen, "
            "and must start/end with a letter or digit",
        )
    if value.split(".", 1)[0] in _WINDOWS_RESERVED_NAMES:
        raise SpaceSelectionError("SPACE_PATH_INVALID", f"Space path is a reserved name: {value}")
    return value


def slugify_space_path(name: str) -> str:
    """Derive a readable, filesystem-safe base path from a Space name."""

    normalized = unicodedata.normalize("NFKC", str(name or "")).casefold()
    slug = _SLUG_SEPARATOR_RE.sub("-", normalized).strip("-.")
    slug = slug[:SLUG_MAX_LENGTH].strip("-.")
    if not slug:
        slug = "space"
    if slug.split(".", 1)[0] in _WINDOWS_RESERVED_NAMES:
        slug = f"space-{slug}"
    return validate_space_path(slug)


def allocate_space_path(
    name: str,
    exists: Callable[[str], bool],
    *,
    max_attempts: int = 100,
) -> str:
    """Return the first unused path derived from ``name``.

    ``exists`` must be case-insensitive.  A random suffix is used if the
    sequential candidates are exhausted; callers should still enforce a unique
    index to survive concurrent creation.
    """

    base = slugify_space_path(name)
    for index in range(1, max_attempts + 1):
        candidate = base if index == 1 else f"{base[: MAX_SPACE_PATH_LENGTH - len(str(index)) - 1]}-{index}"
        try:
            candidate = validate_space_path(candidate)
        except SpaceSelectionError:
            continue
        if not exists(candidate):
            return candidate
    while True:
        suffix = f"{random.randrange(0, 36**6):06x}"[-6:]
        candidate = f"{base[: MAX_SPACE_PATH_LENGTH - len(suffix) - 1]}-{suffix}"
        candidate = validate_space_path(candidate)
        if not exists(candidate):
            return candidate


def render_space_catalog(selection: SpaceSelection | Iterable[SpaceRef]) -> str:
    """Render the model-facing bound-Space block (without the reminder frame)."""

    selection = selection if isinstance(selection, SpaceSelection) else SpaceSelection(tuple(selection))
    if not selection:
        return ""
    lines = ["<bound_spaces>"]
    for space in selection.spaces:
        description = " ".join((space.description or "").split())
        name = space.label
        suffix = f" — {description}" if description else ""
        lines.append(f"- `{space.path}`: {name}{suffix}")
    lines.append("</bound_spaces>")
    return "\n".join(lines)
