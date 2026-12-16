"""File-type icons for `.mcl` and `.mcs` sources.

The SDK ships the canonical icon artwork for both source languages and a small
installer that teaches the operating system about them, so a machine with the
SDK installed shows `.mcl` and `.mcs` files with their own icons in Finder,
Explorer, and the Linux icon themes instead of a generic document icon.

Public surface::

    from mcl_sdk.file_icons import FILE_KINDS, icon_path, install, status, uninstall

`install()` is idempotent and never touches files outside the current user's
home directory.  Every platform implementation reports the exact files and
commands it used through :class:`InstallResult`.
"""

from __future__ import annotations

from .catalog import FILE_KINDS, FileKind, asset_root, icon_path, svg_path
from .installer import InstallResult, install, status, uninstall

__all__ = [
    "FILE_KINDS",
    "FileKind",
    "InstallResult",
    "asset_root",
    "icon_path",
    "install",
    "status",
    "svg_path",
    "uninstall",
]
