"""Windows: per-user file associations with a `DefaultIcon` for each extension.

Explorer reads the icon of an extension from the `DefaultIcon` value of the
ProgID the extension points at.  Everything here is written under
``HKEY_CURRENT_USER\\Software\\Classes``, so no administrator rights are needed
and uninstalling affects only the current user.
"""

from __future__ import annotations

import os
from pathlib import Path

from ._base import BaseFileIcons
from .catalog import FILE_KINDS, icon_path
from .installer import InstallResult

PROGID_PREFIX = "MCL.SourceFile"
DEFAULT_ICON_INDEX = "0"


class WindowsFileIcons(BaseFileIcons):
    platform = "windows"

    @property
    def install_root(self) -> Path:
        local_app_data = os.environ.get("LOCALAPPDATA")
        base = Path(local_app_data) if local_app_data else self.home / "AppData" / "Local"
        return base / "mcl-sdk" / "File Icons"

    def icon_file(self, kind: str) -> Path:
        return self.install_root / f"{kind}.ico"

    def prog_id(self, kind: str) -> str:
        return f"{PROGID_PREFIX}.{kind}"

    # -- registry plan ---------------------------------------------------
    def registry_entries(self) -> list[tuple[str, str, str]]:
        """The (key, value name, value) triples this installer owns."""
        entries: list[tuple[str, str, str]] = []
        for kind in FILE_KINDS:
            prog_id = self.prog_id(kind.kind)
            icon = f'"{self.icon_file(kind.kind)}",{DEFAULT_ICON_INDEX}'
            entries += [
                (f".{kind.extension}", "", prog_id),
                (f".{kind.extension}", "Content Type", kind.mime_type),
                (f".{kind.extension}", "PerceivedType", "text"),
                (prog_id, "", kind.display_name),
                (prog_id, "FriendlyTypeName", kind.display_name),
                (f"{prog_id}\\DefaultIcon", "", icon),
                # Keep the extension's existing "open with" list: Explorer shows
                # the icon above, while the user's editor stays the default app.
                (f".{kind.extension}\\OpenWithProgids", prog_id, ""),
            ]
        return entries

    def install(self, *, dry_run: bool = False) -> InstallResult:
        changed: list[str] = []
        if dry_run:
            planned = [str(self.icon_file(kind.kind)) for kind in FILE_KINDS]
            return self.result("install", planned, dry_run=True)
        for kind in FILE_KINDS:
            self.copy_asset(icon_path(kind.kind, "ico"), self.icon_file(kind.kind), changed)
        import winreg  # noqa: PLC0415 - only importable on Windows

        for key, name, value in self.registry_entries():
            full = f"HKEY_CURRENT_USER\\Software\\Classes\\{key}"
            if _write_value(winreg, key, name, value):
                changed.append(full if not name else f"{full}::{name}")
        self._notify_shell()
        return self.result("install", changed)

    def uninstall(self) -> InstallResult:
        import winreg  # noqa: PLC0415 - only importable on Windows

        changed: list[str] = []
        for key, name, value in self.registry_entries():
            full = f"HKEY_CURRENT_USER\\Software\\Classes\\{key}"
            if _delete_value(winreg, key, name, value):
                changed.append(full if not name else f"{full}::{name}")
        for kind in FILE_KINDS:
            self.remove(self.icon_file(kind.kind), changed)
        if self.install_root.exists() and not any(self.install_root.iterdir()):
            self.remove(self.install_root, changed)
        self._notify_shell()
        return self.result("uninstall", changed)

    def status(self) -> dict[str, object]:
        return {
            "platform": self.platform,
            "installed": all(self.icon_file(kind.kind).exists() for kind in FILE_KINDS),
            "location": str(self.install_root),
            "registered_types": [f".{kind.extension}" for kind in FILE_KINDS],
        }

    def _notify_shell(self) -> None:
        """Ask Explorer to drop its icon cache so the new icons appear."""
        try:
            import ctypes  # noqa: PLC0415

            SHCNE_ASSOCCHANGED = 0x08000000
            SHCNF_IDLIST = 0x0000
            ctypes.windll.shell32.SHChangeNotify(SHCNE_ASSOCCHANGED, SHCNF_IDLIST, None, None)
            self.notes.append("Explorer refreshed the association cache")
        except Exception as error:  # pragma: no cover - Windows-only best effort
            self.notes.append(f"could not refresh the Explorer icon cache: {error}")


def _write_value(winreg, key: str, name: str, value: str) -> bool:
    """Create or update one registry value; returns whether it changed."""
    import winreg as wr

    with wr.CreateKeyEx(wr.HKEY_CURRENT_USER, f"Software\\Classes\\{key}", 0, wr.KEY_READ | wr.KEY_WRITE) as handle:
        try:
            current, _ = wr.QueryValueEx(handle, name)
            if current == value:
                return False
        except FileNotFoundError:
            pass
        wr.SetValueEx(handle, name, 0, wr.REG_SZ, value)
        return True


def _delete_value(winreg, key: str, name: str, value: str) -> bool:
    """Delete a value only when it still holds the value this installer wrote."""
    import winreg as wr

    try:
        with wr.OpenKey(wr.HKEY_CURRENT_USER, f"Software\\Classes\\{key}", 0, wr.KEY_READ | wr.KEY_WRITE) as handle:
            try:
                current, _ = wr.QueryValueEx(handle, name)
            except FileNotFoundError:
                return False
            if current != value:
                return False
            wr.DeleteValue(handle, name)
            if not name:
                # Only drop the key when it is empty; leave user data alone.
                pass
            return True
    except FileNotFoundError:
        return False


__all__ = ["WindowsFileIcons", "PROGID_PREFIX"]
