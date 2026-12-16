"""Platform dispatch for the file-icon installers.

Every installer writes only inside the current user's home directory and is
safe to run twice: the second run reports no changes and leaves the existing
registration alone.
"""

from __future__ import annotations

import platform
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Sequence

Command = Sequence[str]
Runner = Callable[[Command], "subprocess.CompletedProcess[str]"]


@dataclass
class InstallResult:
    """What one install / uninstall run did."""

    platform: str
    action: str
    changed: list[str] = field(default_factory=list)
    commands: list[list[str]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    dry_run: bool = False

    @property
    def changed_anything(self) -> bool:
        return bool(self.changed)


def default_runner(command: Command) -> "subprocess.CompletedProcess[str]":
    return subprocess.run(list(command), capture_output=True, text=True)


def resolve_platform(system: str | None = None) -> str:
    value = (system or platform.system()).lower()
    if value.startswith("darwin") or value == "macos":
        return "macos"
    if value.startswith("win"):
        return "windows"
    if value.startswith("linux"):
        return "linux"
    return value


def make_installer(
    system: str | None = None,
    *,
    home: Path | None = None,
    runner: Runner | None = None,
):
    """Build the installer for `system` (default: the running system)."""
    from .linux import LinuxFileIcons
    from .macos import MacOSFileIcons
    from .windows import WindowsFileIcons

    resolved = resolve_platform(system)
    installer_type = {
        "macos": MacOSFileIcons,
        "windows": WindowsFileIcons,
        "linux": LinuxFileIcons,
    }.get(resolved)
    if installer_type is None:
        raise NotImplementedError(f"file icons are not supported on {system or platform.system()}")
    return installer_type(home=home, runner=runner)


def install(
    *,
    system: str | None = None,
    home: Path | None = None,
    runner: Runner | None = None,
    dry_run: bool = False,
) -> InstallResult:
    """Register `.mcl` / `.mcs` with the operating system's file-icon database."""
    return make_installer(system, home=home, runner=runner).install(dry_run=dry_run)


def uninstall(
    *,
    system: str | None = None,
    home: Path | None = None,
    runner: Runner | None = None,
) -> InstallResult:
    """Remove everything `install()` registered."""
    return make_installer(system, home=home, runner=runner).uninstall()


def status(*, system: str | None = None, home: Path | None = None) -> dict[str, object]:
    """Report whether the file icons are installed for the current user."""
    return make_installer(system, home=home).status()
