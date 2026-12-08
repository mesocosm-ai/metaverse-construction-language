"""File-backed Spaces for the standalone reference host."""

from __future__ import annotations

import json
import shutil
from dataclasses import dataclass
from pathlib import Path

from ..host.filesystem import (
    FileSpaceError,
    FileSpaceRegistry,
    FileSpaceSourceStore,
    SPACE_MD,
    SpaceManifest,
    set_space_manifest_name,
)
from ..host.space import SpaceRef
from ..domain.contract.pages import SpacePageIndex, derive_page_index, source_path_for_route

MAX_SPACE_NAME_LENGTH = 120


def _validate_space_name(raw: object) -> str:
    if not isinstance(raw, str):
        raise FileSpaceError("SPACE_NAME_REQUIRED", "A Space name string is required.")
    value = raw.strip()
    if not value:
        raise FileSpaceError("SPACE_NAME_REQUIRED", "A Space name is required.")
    if len(value) > MAX_SPACE_NAME_LENGTH:
        raise FileSpaceError(
            "SPACE_NAME_TOO_LONG",
            f"A Space name must be at most {MAX_SPACE_NAME_LENGTH} characters.",
        )
    if any(character in value for character in ("\n", "\r", "\x00")):
        raise FileSpaceError("SPACE_NAME_INVALID", "A Space name must be a single line of text.")
    return value


@dataclass(frozen=True)
class ReferenceSpace:
    ref: SpaceRef
    root: Path
    mcl_source: str
    mcs_source: str
    data: dict
    data_version: int
    pages: dict = None
    page_index: SpacePageIndex = None
    # Runtime V2 rollout mode from SPACE.md (``strict``/``compat``/``legacy``);
    # empty means the host default applies.
    runtime_mode: str = ""

    def page_source(self, route: str) -> str:
        pages = self.pages or {}
        try:
            relative = source_path_for_route(route)
        except Exception:
            return ""
        if relative in pages:
            return pages[relative]
        # A page may also be addressed by its relative path directly.
        return pages.get(str(route or "").lstrip("/"), "")


class ReferenceSpaces:
    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).expanduser().resolve()
        self.registry = FileSpaceRegistry(self.root)
        self.sources = FileSpaceSourceStore(self.registry)
        # Parsed Space snapshots, keyed by directory name and invalidated by the
        # mtimes/sizes of data.json, the root sources and every routed page.
        self._space_cache: dict[str, tuple[tuple, ReferenceSpace]] = {}

    def list(self) -> list[SpaceRef]:
        return self.registry.list_spaces()

    def get(self, space_id: str) -> ReferenceSpace | None:
        space = self.registry.selection().by_path(space_id) or self.registry.selection().by_id(space_id)
        if space is None:
            return None
        root = self.sources.space_root(space)
        fingerprint = self._fingerprint(root)
        cached = self._space_cache.get(space.path)
        if cached is not None and cached[0] == fingerprint:
            return cached[1]
        mcl_source = self._read_optional(space, "main.mcl")
        mcs_source = self._read_optional(space, "main.mcs")
        data, data_version = self._read_data(root)
        pages = self._read_pages(space)
        try:
            runtime_mode = str(self.sources.read_space_md(space).runtime or "")
        except Exception:
            runtime_mode = ""
        result = ReferenceSpace(
            ref=space,
            root=root,
            mcl_source=mcl_source,
            mcs_source=mcs_source,
            data=data,
            data_version=data_version,
            pages=pages,
            page_index=derive_page_index(pages.keys(), route_sources=pages),
            runtime_mode=runtime_mode,
        )
        self._space_cache[space.path] = (fingerprint, result)
        return result

    def _fingerprint(self, root: Path) -> tuple:
        """Cheap change detector: stat-only, no file contents."""
        parts: list = []
        for name in ("data.json", "main.mcl", "main.mcs", "SPACE.md"):
            path = root / name
            try:
                stat = path.stat()
            except OSError:
                parts.extend((0, 0))
            else:
                parts.extend((stat.st_mtime_ns, stat.st_size))
        try:
            pages = tuple(
                (path.relative_to(root).as_posix(), path.stat().st_mtime_ns, path.stat().st_size)
                for path in sorted(root.rglob("*.mcl"))
                if path.is_file()
            )
        except OSError:
            pages = ()
        parts.append(pages)
        return tuple(parts)

    def _read_pages(self, space: SpaceRef) -> dict:
        """Read every routed ``.mcl`` page so the index is file-derived."""
        pages = {}
        try:
            relatives = self.sources.list_sources(space)
        except Exception:
            relatives = ["main.mcl", "main.mcs"]
        for relative in relatives:
            if not relative.casefold().endswith(".mcl"):
                continue
            try:
                pages[relative] = self.sources.read_source(space, relative)
            except Exception:
                continue
        return pages

    def context(self, space_id: str) -> str:
        space = self.get(space_id)
        if space is None:
            raise KeyError(space_id)
        return self.sources.read_source(space.ref, "SPACE.md")

    def manifest(self, space_id: str) -> SpaceManifest:
        space = self.get(space_id)
        if space is None:
            raise KeyError(space_id)
        return self.sources.read_space_md(space.ref)

    def rename(self, space_id: str, name: object) -> ReferenceSpace | None:
        """Set the display name in ``SPACE.md`` without moving the directory."""
        space = self.get(space_id)
        if space is None:
            return None
        value = _validate_space_name(name)
        try:
            current = self.sources.read_source(space.ref, SPACE_MD)
        except FileSpaceError:
            current = ""
        try:
            self.sources.write_source(space.ref, set_space_manifest_name(current, value), SPACE_MD)
        except OSError as exc:
            raise FileSpaceError("SPACE_WRITE_FAILED", str(exc)) from exc
        return self.get(space_id)

    def delete(self, space_id: str) -> SpaceRef | None:
        """Remove one Space directory; only direct children of the root qualify."""
        space = self.get(space_id)
        if space is None:
            return None
        root = space.root.resolve()
        if root == self.root or root.parent != self.root or root.is_symlink():
            raise FileSpaceError("SPACE_DELETE_FORBIDDEN", f"Refusing to delete {root}")
        try:
            shutil.rmtree(root)
        except OSError as exc:
            raise FileSpaceError("SPACE_DELETE_FAILED", str(exc)) from exc
        self._space_cache.pop(space.ref.path, None)
        return space.ref

    def write_data(self, space: ReferenceSpace, data: dict, data_version: int) -> None:
        target = space.root / "data.json"
        payload = {"version": int(data_version), "data": data}
        temporary = target.with_name(f".{target.name}.tmp")
        # Compact output: the reference host writes the whole document on a data
        # change; pretty-printing only multiplies that I/O and the next parse.
        temporary.write_text(
            json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
            encoding="utf-8",
        )
        temporary.replace(target)
        # The next read rebuilds from disk once; avoid serving the old snapshot.
        self._space_cache.pop(space.ref.path, None)

    def _read_optional(self, space: SpaceRef, relative: str) -> str:
        try:
            return self.sources.read_source(space, relative)
        except Exception:
            return ""

    def _read_data(self, root: Path) -> tuple[dict, int]:
        path = root / "data.json"
        if not path.is_file():
            return {}, 1
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}, 1
        if isinstance(payload, dict) and isinstance(payload.get("data"), dict):
            return dict(payload["data"]), int(payload.get("version") or 1)
        if isinstance(payload, dict):
            return dict(payload), 1
        return {}, 1
