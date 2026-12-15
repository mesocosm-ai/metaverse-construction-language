"""File-backed reference host for Spaces and MCL/MCS sources.

A directory is a Space.  Its directory name is the Space :attr:`SpaceRef.path`;
``SPACE.md`` frontmatter supplies the display name and description.  This is the
smallest host that proves the MCL SDK is independent from any specific host,
and it is also the shared editing primitive for hosts that expose file-edit tools.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Iterable, Literal

from .space import (
    SpaceRef,
    SpaceSelection,
    SpaceSelectionError,
    validate_space_path,
)

SPACE_MD = "SPACE.md"
EDIT_TYPES = ("write", "replace", "insert_after")


class FileSpaceError(ValueError):
    """A file host failure with a stable code."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class SourceEditError(ValueError):
    """A structured source-edit failure (safe to surface to a tool caller)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class SpaceManifest:
    name: str = ""
    description: str = ""
    body: str = ""
    # Runtime V2 rollout switch: ``strict`` | ``compat`` | ``legacy``.
    # Empty means "whatever the host default is".
    runtime: str = ""


@dataclass(frozen=True)
class SourceEditResult:
    content: str
    inserted_lines: int = 0
    deleted_lines: int = 0

    @property
    def stats(self) -> dict[str, int]:
        return {
            "inserted_lines": self.inserted_lines,
            "deleted_lines": self.deleted_lines,
        }


def _parse_frontmatter_value(raw: str) -> str:
    value = raw.strip()
    if not value:
        return ""
    if value[:1] == value[-1:] and value[:1] in {'"', "'"}:
        if value[:1] == '"':
            try:
                return str(json.loads(value))
            except json.JSONDecodeError:
                return value[1:-1]
        return value[1:-1].replace("''", "'")
    return value


def parse_space_md(content: str) -> SpaceManifest:
    """Parse the tiny YAML-ish frontmatter used by ``SPACE.md``."""

    text = (content or "").replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")
    if not lines or lines[0].strip() != "---":
        return SpaceManifest(body=text)
    try:
        end = next(index for index in range(1, len(lines)) if lines[index].strip() == "---")
    except StopIteration:
        return SpaceManifest(body=text)

    values: dict[str, str] = {}
    for line in lines[1:end]:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, separator, value = line.partition(":")
        if not separator:
            continue
        values[key.strip().casefold()] = _parse_frontmatter_value(value)
    body = "\n".join(lines[end + 1:]).lstrip("\n")
    return SpaceManifest(
        name=values.get("name", ""),
        description=values.get("description", ""),
        body=body,
        runtime=values.get("runtime", "") or values.get("runtime_mode", ""),
    )


def set_space_manifest_name(content: str, name: str) -> str:
    """Return ``SPACE.md`` content with its frontmatter ``name`` set.

    The body, description, and every other frontmatter key are preserved. A
    missing frontmatter block is created; a missing ``name`` key is inserted.
    The value is JSON-quoted so names containing ``:``, quotes, or ``#`` survive
    the tiny frontmatter parser.
    """

    value = json.dumps(name, ensure_ascii=False)
    text = (content or "").replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")
    if lines and lines[0].strip() == "---":
        try:
            end = next(index for index in range(1, len(lines)) if lines[index].strip() == "---")
        except StopIteration:
            end = -1
        if end > 0:
            for index in range(1, end):
                key, separator, _ = lines[index].partition(":")
                if separator and key.strip().casefold() == "name":
                    lines[index] = f"name: {value}"
                    return "\n".join(lines)
            lines.insert(end, f"name: {value}")
            return "\n".join(lines)
    body = text.lstrip("\n")
    header = f"---\nname: {value}\n---\n"
    return f"{header}\n{body}" if body else header


def _safe_relative_path(raw: str) -> PurePosixPath:
    if not isinstance(raw, str) or "\x00" in raw:
        raise FileSpaceError("INVALID_PATH", "Path must be a JSON string")
    value = raw.strip().replace("\\", "/")
    if not value:
        raise FileSpaceError("INVALID_PATH", "A relative path is required")
    path = PurePosixPath(value)
    if path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
        raise FileSpaceError("INVALID_PATH", f"Path traversal is forbidden: {raw!r}")
    return path


def _line_count(value: str) -> int:
    if not value:
        return 0
    return len(value.splitlines())


def apply_source_edit(
    current: str,
    *,
    edit_type: str,
    exist_content: str = "",
    input_content: str = "",
    replace_all: bool = False,
) -> SourceEditResult:
    """Apply one exact-text edit and return the new source plus line stats.

    The function never raises a host-specific exception type beyond
    :class:`SourceEditError`, so a Python or TypeScript tool layer can translate
    the code into model-facing output.
    """

    if edit_type not in EDIT_TYPES:
        raise SourceEditError("INVALID_EDIT_TYPE", f"Unknown edit type: {edit_type!r}")
    current = current or ""

    if edit_type == "write":
        return SourceEditResult(input_content or "", inserted_lines=_line_count(input_content), deleted_lines=_line_count(current))

    if not exist_content:
        if not current:
            return SourceEditResult(input_content or "", inserted_lines=_line_count(input_content))
        raise SourceEditError(
            "EXIST_CONTENT_REQUIRED",
            "exist_content is required for replace and insert_after operations unless the file is empty.",
        )

    count = current.count(exist_content)
    if count == 0:
        raise SourceEditError(
            "NO_MATCH_FOUND",
            "exist_content was not found in the source; indentation and newlines must match exactly.",
        )

    if edit_type == "replace":
        if count > 1 and not replace_all:
            raise SourceEditError(
                "MULTIPLE_MATCHES",
                f"exist_content occurs {count} times; provide more context or set replace_all.",
            )
        replace_count = count if replace_all else 1
        updated = current.replace(exist_content, input_content or "", replace_count)
        return SourceEditResult(
            updated,
            inserted_lines=_line_count(input_content) * replace_count,
            deleted_lines=_line_count(exist_content) * replace_count,
        )

    if count > 1:
        raise SourceEditError(
            "MULTIPLE_MATCHES",
            f"insert_after anchor occurs {count} times; provide a unique anchor.",
        )
    updated = current.replace(exist_content, f"{exist_content}\n{input_content or ''}", 1)
    return SourceEditResult(updated, inserted_lines=_line_count(input_content))


class FileSpaceRegistry:
    """Discover Spaces from direct child directories of ``root``."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).expanduser().resolve()

    def list_spaces(self) -> list[SpaceRef]:
        if not self.root.is_dir():
            return []
        spaces: list[SpaceRef] = []
        for item in sorted(self.root.iterdir(), key=lambda value: value.name.casefold()):
            if not item.is_dir() or item.is_symlink() or item.name.startswith("."):
                continue
            try:
                path = validate_space_path(item.name)
            except SpaceSelectionError:
                continue
            manifest = SpaceManifest()
            manifest_path = item / SPACE_MD
            if manifest_path.is_file() and not manifest_path.is_symlink():
                try:
                    manifest = parse_space_md(manifest_path.read_text(encoding="utf-8"))
                except (OSError, UnicodeDecodeError):
                    manifest = SpaceManifest()
            spaces.append(SpaceRef(id=path, path=path, name=manifest.name, description=manifest.description, root=str(item)))
        return spaces

    def selection(self) -> SpaceSelection:
        return SpaceSelection(tuple(self.list_spaces()))

    def get(self, path: str) -> SpaceRef:
        from .space import resolve_space

        return resolve_space(self.selection(), path)


class FileSpaceSourceStore:
    """Read, write, and edit MCL sources beneath one Space directory."""

    def __init__(self, registry: FileSpaceRegistry) -> None:
        self.registry = registry

    def space_root(self, space: SpaceRef) -> Path:
        root = Path(space.root).expanduser().resolve() if space.root else (self.registry.root / space.path).resolve()
        registry_root = self.registry.root.resolve()
        try:
            root.relative_to(registry_root)
        except ValueError as exc:
            raise FileSpaceError("SPACE_ESCAPE", f"Space root escapes the registry: {root}") from exc
        return root

    def _resolve(self, space: SpaceRef, relative: str, *, must_exist: bool = False) -> Path:
        relative_path = _safe_relative_path(relative)
        root = self.space_root(space)
        candidate = root.joinpath(*relative_path.parts)
        current = root
        for part in relative_path.parts:
            current = current / part
            if current.exists() and current.is_symlink():
                raise FileSpaceError("UNSAFE_PATH", "Symlinks are not allowed in a Space")
        try:
            candidate.resolve(strict=False).relative_to(root)
        except (OSError, ValueError) as exc:
            raise FileSpaceError("INVALID_PATH", f"Path escapes the Space: {relative!r}") from exc
        if must_exist and not candidate.is_file():
            raise FileSpaceError("PATH_NOT_FOUND", f"File not found: {relative}")
        return candidate

    def read_source(self, space: SpaceRef, relative: str = "main.mcl") -> str:
        path = self._resolve(space, relative, must_exist=True)
        try:
            return path.read_text(encoding="utf-8")
        except OSError as exc:
            raise FileSpaceError("READ_FAILED", str(exc)) from exc

    def write_source(self, space: SpaceRef, content: str, relative: str = "main.mcl") -> None:
        path = self._resolve(space, relative)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(f".{path.name}.tmp")
        temporary.write_text(content, encoding="utf-8", newline="\n")
        temporary.replace(path)

    def read_space_md(self, space: SpaceRef) -> SpaceManifest:
        try:
            return parse_space_md(self.read_source(space, SPACE_MD))
        except FileSpaceError:
            return SpaceManifest()

    def apply_edit(
        self,
        space: SpaceRef,
        *,
        edit_type: str,
        exist_content: str = "",
        input_content: str = "",
        replace_all: bool = False,
        relative: str = "main.mcl",
    ) -> SourceEditResult:
        current = self.read_source(space, relative) if self._resolve(space, relative).is_file() else ""
        result = apply_source_edit(
            current,
            edit_type=edit_type,
            exist_content=exist_content,
            input_content=input_content,
            replace_all=replace_all,
        )
        self.write_source(space, result.content, relative)
        return result

    def list_sources(self, space: SpaceRef) -> list[str]:
        root = self.space_root(space)
        return sorted(
            item.relative_to(root).as_posix()
            for item in root.rglob("*")
            if item.is_file() and not item.is_symlink()
        )
