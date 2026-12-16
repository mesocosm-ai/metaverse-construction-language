"""macOS: a tiny helper app bundle that exports the two document types.

macOS resolves a file icon through LaunchServices: the application that exports
a uniform type identifier supplies both the type's icon and the document-type
declaration.  A standalone Python process cannot add itself to that database, so
the SDK writes a minimal helper app into the user's Application Support folder,
declares `im.mesocosm.mcl` / `im.mesocosm.mcs` with the shipped `.icns` files,
and registers the bundle with `lsregister`.

The helper is not meant to be opened: it declares the `Viewer` role with an
`Alternate` handler rank, so double-clicking a `.mcl` file keeps using whatever
editor the user already configured.  If it is opened explicitly, the launcher
forwards the file to Mesocosm when installed and to the default text editor
otherwise.
"""

from __future__ import annotations

import plistlib
from pathlib import Path

from ._base import BaseFileIcons
from .catalog import FILE_KINDS, icon_path
from .installer import InstallResult, Runner

BUNDLE_IDENTIFIER = "im.mesocosm.mcl-file-icons"
BUNDLE_NAME = "MCL File Icons"
EXECUTABLE_NAME = "mcl-file-icons"
LSREGISTER = (
    "/System/Library/Frameworks/CoreServices.framework/Frameworks/"
    "LaunchServices.framework/Support/lsregister"
)

LAUNCHER = """#!/bin/sh
# MCL File Icons helper. Declares the .mcl / .mcs document types for
# LaunchServices; opening a file forwards it to Mesocosm when installed.
for file in "$@"; do
  [ -e "$file" ] || continue
  if [ -d "/Applications/Mesocosm.app" ]; then
    open -a "/Applications/Mesocosm.app" "$file"
  else
    open -t "$file"
  fi
done
"""


class MacOSFileIcons(BaseFileIcons):
    platform = "macos"

    #: Where the helper bundle lives; LaunchServices may remember this path.
    @property
    def install_root(self) -> Path:
        return self.home / "Library" / "Application Support" / "mcl-sdk" / "File Icons"

    @property
    def app_path(self) -> Path:
        return self.install_root / f"{BUNDLE_NAME}.app"

    @property
    def contents(self) -> Path:
        return self.app_path / "Contents"

    def info_plist(self, version: str) -> dict[str, object]:
        """The bundle metadata: exported types, document claims, and icons."""
        document_types = []
        exported_types = []
        for kind in FILE_KINDS:
            icon_file = f"{kind.kind}.icns"
            document_types.append(
                {
                    "CFBundleTypeName": kind.display_name,
                    "CFBundleTypeRole": "Viewer",
                    # Alternate keeps the user's editor as the default opener;
                    # the claim still supplies the document icon.
                    "LSHandlerRank": "Alternate",
                    "LSItemContentTypes": [kind.uti],
                    "CFBundleTypeIconFile": icon_file,
                }
            )
            exported_types.append(
                {
                    "UTTypeIdentifier": kind.uti,
                    "UTTypeDescription": kind.display_name,
                    "UTTypeConformsTo": ["public.source-code", "public.plain-text"],
                    "UTTypeTagSpecification": {
                        "public.filename-extension": [kind.extension],
                        "public.mime-type": [kind.mime_type],
                    },
                    "UTTypeIconFile": icon_file,
                }
            )
        return {
            "CFBundleIdentifier": BUNDLE_IDENTIFIER,
            "CFBundleName": BUNDLE_NAME,
            "CFBundleDisplayName": BUNDLE_NAME,
            "CFBundleExecutable": EXECUTABLE_NAME,
            "CFBundlePackageType": "APPL",
            "CFBundleSignature": "????",
            "CFBundleShortVersionString": version,
            "CFBundleVersion": version,
            "CFBundleIconFile": "mcl.icns",
            "LSMinimumSystemVersion": "11.0",
            "LSUIElement": True,
            "NSHighResolutionCapable": True,
            "CFBundleDocumentTypes": document_types,
            "UTExportedTypeDeclarations": exported_types,
        }

    def write_bundle(self, version: str, changed: list[str]) -> None:
        resources = self.contents / "Resources"
        macos = self.contents / "MacOS"
        self.write_file(self.contents / "Info.plist", plistlib.dumps(self.info_plist(version)), changed)
        for kind in FILE_KINDS:
            self.copy_asset(icon_path(kind.kind, "icns"), resources / f"{kind.kind}.icns", changed)
        launcher = macos / EXECUTABLE_NAME
        if self.write_file(launcher, LAUNCHER, changed) or not launcher.stat().st_mode & 0o111:
            launcher.chmod(0o755)

    def install(self, *, dry_run: bool = False) -> InstallResult:
        version = _sdk_version()
        changed: list[str] = []
        if dry_run:
            missing = not self.app_path.exists()
            planned = [self.app_path.as_posix()] if missing else []
            return self.result("install", planned, dry_run=True)
        self.write_bundle(version, changed)
        # Bump the modification date so a previously registered copy refreshes
        # its cached declarations instead of being skipped as unchanged.
        self.app_path.touch()
        if self.run([LSREGISTER, "-f", str(self.app_path)]):
            self.notes.append("LaunchServices registered the document types")
        self.notes.append("Relaunch Finder (or log out and back in) if the icons do not repaint immediately")
        return self.result("install", changed)

    def uninstall(self) -> InstallResult:
        changed: list[str] = []
        if self.app_path.exists():
            self.run([LSREGISTER, "-u", str(self.app_path)])
        self.remove(self.app_path, changed)
        root = self.install_root
        if root.exists() and not any(root.iterdir()):
            self.remove(root, changed)
        return self.result("uninstall", changed)

    def status(self) -> dict[str, object]:
        return {
            "platform": self.platform,
            "installed": self.app_path.exists() and (self.contents / "Info.plist").exists(),
            "location": str(self.app_path),
            "registered_types": [kind.uti for kind in FILE_KINDS],
        }


def _sdk_version() -> str:
    """Version stamped into the helper bundle (kept in step with the package)."""
    try:
        from importlib.metadata import version

        return version("mcl-sdk")
    except Exception:  # source checkout without an installed distribution
        return "0.0.0"


__all__ = ["MacOSFileIcons", "BUNDLE_IDENTIFIER", "LSREGISTER", "Runner"]
