"""Shared behaviour for the per-platform file-icon installers."""

from __future__ import annotations

import shutil
from pathlib import Path

from .catalog import FILE_KINDS
from .installer import InstallResult, Runner, default_runner


class BaseFileIcons:
    """Common helpers: home resolution, file copying, command reporting."""

    platform = "unknown"

    def __init__(self, *, home: Path | None = None, runner: Runner | None = None) -> None:
        self.home = Path(home) if home is not None else Path.home()
        self.runner = runner or default_runner
        self.commands: list[list[str]] = []
        self.notes: list[str] = []

    # -- helpers ---------------------------------------------------------
    def run(self, command: list[str]) -> bool:
        """Run a system command and remember it for the report."""
        self.commands.append(list(command))
        try:
            result = self.runner(command)
        except OSError as error:  # the tool is not installed
            self.notes.append(f"{command[0]} unavailable: {error}")
            return False
        if result.returncode != 0:
            detail = (result.stderr or result.stdout or "").strip().splitlines()
            self.notes.append(f"{command[0]} exited {result.returncode}" + (f": {detail[0]}" if detail else ""))
            return False
        return True

    def write_file(self, path: Path, data: bytes | str, changed: list[str]) -> bool:
        """Write `data` unless the file already has exactly that content."""
        payload = data.encode("utf-8") if isinstance(data, str) else data
        if path.exists() and path.read_bytes() == payload:
            return False
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload)
        changed.append(str(path))
        return True

    def copy_asset(self, source: Path, target: Path, changed: list[str]) -> bool:
        if target.exists() and target.read_bytes() == source.read_bytes():
            return False
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        changed.append(str(target))
        return True

    def remove(self, path: Path, changed: list[str]) -> bool:
        if not path.exists():
            return False
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink()
        changed.append(str(path))
        return True

    # -- interface -------------------------------------------------------
    def status(self) -> dict[str, object]:
        raise NotImplementedError

    def install(self, *, dry_run: bool = False) -> InstallResult:
        raise NotImplementedError

    def uninstall(self) -> InstallResult:
        raise NotImplementedError

    # -- report ----------------------------------------------------------
    def result(self, action: str, changed: list[str], dry_run: bool = False) -> InstallResult:
        return InstallResult(
            platform=self.platform,
            action=action,
            changed=list(changed),
            commands=list(self.commands),
            notes=list(self.notes),
            dry_run=dry_run,
        )

    @staticmethod
    def kinds():
        return FILE_KINDS
