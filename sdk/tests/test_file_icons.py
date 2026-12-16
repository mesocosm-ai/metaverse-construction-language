"""Tests for the shipped `.mcl` / `.mcs` file icons and their installers."""

from __future__ import annotations

import json
import plistlib
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

from mcl_sdk.file_icons import FILE_KINDS, asset_root, icon_path, install, status, svg_path, uninstall
from mcl_sdk.file_icons import cli
from mcl_sdk.file_icons.catalog import ICO_SIZES, ICNS_SIZES, PNG_SIZES, kind_for
from mcl_sdk.file_icons.installer import make_installer, resolve_platform
from mcl_sdk.file_icons.linux import THEME_SIZES, LinuxFileIcons
from mcl_sdk.file_icons.macos import BUNDLE_IDENTIFIER, MacOSFileIcons
from mcl_sdk.file_icons.windows import PROGID_PREFIX, WindowsFileIcons


class RecordingRunner:
    """Stand-in for `subprocess.run` that records every command."""

    def __init__(self, returncode: int = 0) -> None:
        self.calls: list[list[str]] = []
        self.returncode = returncode

    def __call__(self, command) -> subprocess.CompletedProcess[str]:
        self.calls.append(list(command))
        return subprocess.CompletedProcess(list(command), self.returncode, "", "")


def _png_size(payload: bytes) -> tuple[int, int]:
    """Read width and height straight out of a PNG IHDR chunk."""
    assert payload[:8] == b"\x89PNG\r\n\x1a\n"
    assert payload[12:16] == b"IHDR"
    return struct.unpack(">II", payload[16:24])


def _icns_entries(path: Path) -> dict[str, bytes]:
    """Split an ICNS container into its `icp4`/`ic07`/... entries."""
    data = path.read_bytes()
    assert data[:4] == b"icns", path
    assert struct.unpack(">I", data[4:8])[0] == len(data), path
    entries: dict[str, bytes] = {}
    offset = 8
    while offset < len(data):
        code = data[offset : offset + 4].decode("ascii")
        length = struct.unpack(">I", data[offset + 4 : offset + 8])[0]
        entries[code] = data[offset + 8 : offset + length]
        offset += length
    return entries


def _ico_entries(path: Path) -> dict[int, bytes]:
    """Split an ICO container into ``{pixel size: PNG payload}``."""
    data = path.read_bytes()
    reserved, kind, count = struct.unpack("<HHH", data[:6])
    assert (reserved, kind, count) == (0, 1, len(ICO_SIZES)), path
    entries: dict[int, bytes] = {}
    for index in range(count):
        entry = data[6 + 16 * index : 6 + 16 * (index + 1)]
        size, offset = struct.unpack("<II", entry[8:16])
        entries[entry[0] or 256] = data[offset : offset + size]
    return entries


class CatalogTests(unittest.TestCase):
    def test_kinds_are_unique(self) -> None:
        self.assertEqual([kind.kind for kind in FILE_KINDS], ["mcl", "mcs"])
        self.assertEqual(len({kind.extension for kind in FILE_KINDS}), len(FILE_KINDS))
        self.assertEqual(len({kind.uti for kind in FILE_KINDS}), len(FILE_KINDS))
        self.assertEqual(len({kind.mime_type for kind in FILE_KINDS}), len(FILE_KINDS))

    def test_identifiers_are_reverse_dns(self) -> None:
        for kind in FILE_KINDS:
            self.assertTrue(kind.uti.startswith("im."), kind.uti)
            self.assertEqual(kind.uti, kind.uti.lower())
            self.assertEqual(kind.extension, kind.kind)
            self.assertTrue(kind.display_name)

    def test_kind_for_accepts_dot_and_case(self) -> None:
        self.assertIs(kind_for("mcl"), FILE_KINDS[0])
        self.assertIs(kind_for(".MCS"), FILE_KINDS[1])
        with self.assertRaises(KeyError):
            kind_for("mclx")

    def test_assets_are_shipped(self) -> None:
        root = asset_root()
        self.assertTrue(root.is_dir())
        for kind in FILE_KINDS:
            for variant in ("color", "mono", "reverse"):
                path = svg_path(kind.kind, variant)
                self.assertTrue(path.exists(), path)
                self.assertIn("<svg", path.read_text(encoding="utf-8"))
            for format in ("icns", "ico"):
                self.assertTrue(icon_path(kind.kind, format).stat().st_size > 0)
            for size in PNG_SIZES:
                self.assertEqual(_png_size(icon_path(kind.kind, "png", size).read_bytes()), (size, size))

    def test_icns_carries_a_full_size_ladder(self) -> None:
        """IconServices falls back to the generic page icon below 512 px."""
        for kind in FILE_KINDS:
            entries = _icns_entries(icon_path(kind.kind, "icns"))
            self.assertEqual(set(entries), {"icp4", "icp5", "icp6", "ic07", "ic08", "ic09", "ic10"})
            sizes = sorted(_png_size(payload)[0] for payload in entries.values())
            self.assertEqual(sizes, list(ICNS_SIZES))
            self.assertGreaterEqual(max(sizes), 512)
            for payload in entries.values():
                width, height = _png_size(payload)
                self.assertEqual(width, height)

    def test_ico_carries_every_explorer_size(self) -> None:
        for kind in FILE_KINDS:
            entries = _ico_entries(icon_path(kind.kind, "ico"))
            self.assertEqual(sorted(entries), list(ICO_SIZES))
            for size, payload in entries.items():
                self.assertEqual(_png_size(payload), (size, size))

    def test_icon_path_rejects_bad_arguments(self) -> None:
        with self.assertRaises(ValueError):
            icon_path("mcl", "png")
        with self.assertRaises(ValueError):
            icon_path("mcl", "png", 17)
        with self.assertRaises(ValueError):
            icon_path("mcl", "icns", 256)
        with self.assertRaises(ValueError):
            icon_path("mcl", "gif")
        with self.assertRaises(ValueError):
            svg_path("mcl", "outline")
        with self.assertRaises(FileNotFoundError):
            svg_path("nope")


class DispatchTests(unittest.TestCase):
    def test_platform_resolution(self) -> None:
        self.assertEqual(resolve_platform("Darwin"), "macos")
        self.assertEqual(resolve_platform("Windows"), "windows")
        self.assertEqual(resolve_platform("Linux"), "linux")

    def test_each_supported_platform_builds_an_installer(self) -> None:
        for system, expected in (("macos", MacOSFileIcons), ("windows", WindowsFileIcons), ("linux", LinuxFileIcons)):
            self.assertIsInstance(make_installer(system), expected)

    def test_unknown_platform_is_rejected(self) -> None:
        with self.assertRaises(NotImplementedError):
            make_installer("plan9")


class MacOSInstallerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.home = Path(self.temp.name)
        self.runner = RecordingRunner()
        self.installer = make_installer("macos", home=self.home, runner=self.runner)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_dry_run_writes_nothing(self) -> None:
        result = self.installer.install(dry_run=True)
        self.assertTrue(result.dry_run)
        self.assertEqual(result.changed, [str(self.installer.app_path)])
        self.assertFalse(self.installer.app_path.exists())
        self.assertEqual(self.runner.calls, [])

    def test_bundle_declares_both_document_types(self) -> None:
        result = self.installer.install()
        self.assertEqual(result.platform, "macos")
        contents = self.installer.contents
        self.assertTrue((contents / "Info.plist").exists())

        plist = plistlib.loads((contents / "Info.plist").read_bytes())
        self.assertEqual(plist["CFBundleIdentifier"], BUNDLE_IDENTIFIER)
        self.assertEqual(plist["CFBundlePackageType"], "APPL")
        self.assertTrue(plist["LSUIElement"])

        document_types = plist["CFBundleDocumentTypes"]
        self.assertEqual(len(document_types), len(FILE_KINDS))
        for declaration, kind in zip(document_types, FILE_KINDS):
            self.assertEqual(declaration["CFBundleTypeRole"], "Viewer")
            # Alternate keeps whatever editor the user already chose as the opener.
            self.assertEqual(declaration["LSHandlerRank"], "Alternate")
            self.assertEqual(declaration["LSItemContentTypes"], [kind.uti])
            icon_file = contents / "Resources" / declaration["CFBundleTypeIconFile"]
            self.assertTrue(icon_file.exists(), icon_file)
            self.assertEqual(icon_file.suffix, ".icns")

        exported = {entry["UTTypeIdentifier"]: entry for entry in plist["UTExportedTypeDeclarations"]}
        self.assertEqual(set(exported), {kind.uti for kind in FILE_KINDS})
        for kind in FILE_KINDS:
            entry = exported[kind.uti]
            self.assertIn("public.plain-text", entry["UTTypeConformsTo"])
            self.assertIn("public.source-code", entry["UTTypeConformsTo"])
            self.assertEqual(entry["UTTypeTagSpecification"]["public.filename-extension"], [kind.extension])
            self.assertEqual(entry["UTTypeTagSpecification"]["public.mime-type"], [kind.mime_type])
            self.assertEqual(entry["UTTypeIconFile"], f"{kind.kind}.icns")

    def test_launcher_is_executable(self) -> None:
        self.installer.install()
        launcher = self.installer.contents / "MacOS" / "mcl-file-icons"
        self.assertTrue(launcher.exists())
        self.assertTrue(launcher.stat().st_mode & 0o111)
        self.assertTrue(launcher.read_text(encoding="utf-8").startswith("#!/bin/sh"))

    def test_registers_bundle_with_launch_services(self) -> None:
        self.installer.install()
        flags = [call for call in self.runner.calls if call[0].endswith("lsregister")]
        self.assertEqual(len(flags), 1)
        self.assertEqual(flags[0][1], "-f")
        self.assertEqual(flags[0][2], str(self.installer.app_path))

    def test_install_is_idempotent(self) -> None:
        self.installer.install()
        second = self.installer.install()
        self.assertEqual(second.changed, [])

    def test_install_repairs_a_modified_plist_only(self) -> None:
        self.installer.install()
        plist_path = self.installer.contents / "Info.plist"
        plist_path.write_bytes(b"stale")
        again = self.installer.install()
        self.assertEqual(again.changed, [str(plist_path)])

    def test_status_and_uninstall(self) -> None:
        self.assertFalse(self.installer.status()["installed"])
        self.installer.install()
        report = self.installer.status()
        self.assertTrue(report["installed"])
        self.assertEqual(report["registered_types"], [kind.uti for kind in FILE_KINDS])

        result = self.installer.uninstall()
        self.assertIn(str(self.installer.app_path), result.changed)
        self.assertFalse(self.installer.app_path.exists())
        self.assertFalse(self.installer.status()["installed"])
        unregister = [call for call in self.runner.calls if call[1] == "-u"]
        self.assertEqual(len(unregister), 1)

    def test_failed_registration_is_reported_not_raised(self) -> None:
        installer = make_installer("macos", home=self.home, runner=RecordingRunner(returncode=1))
        result = installer.install()
        self.assertTrue(result.changed)
        self.assertTrue(any("exited 1" in note for note in result.notes))


class WindowsPlanTests(unittest.TestCase):
    """The registry plan is testable everywhere; only writing it is Windows-only."""

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.installer = make_installer("windows", home=Path(self.temp.name))

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_extension_points_at_an_icon_bearing_prog_id(self) -> None:
        entries = dict(
            ((key, name), value) for key, name, value in self.installer.registry_entries()
        )
        for kind in FILE_KINDS:
            prog_id = f"{PROGID_PREFIX}.{kind.kind}"
            self.assertEqual(entries[(f".{kind.extension}", "")], prog_id)
            self.assertEqual(entries[(f".{kind.extension}", "Content Type")], kind.mime_type)
            self.assertEqual(entries[(prog_id, "FriendlyTypeName")], kind.display_name)
            icon = entries[(f"{prog_id}\\DefaultIcon", "")]
            self.assertTrue(icon.startswith('"'))
            self.assertTrue(icon.endswith('",0'))
            self.assertTrue(icon.strip('"').split('"')[0].endswith(f"{kind.kind}.ico"))

    def test_open_with_list_is_populated_but_default_is_not_overridden(self) -> None:
        keys = {(key, name) for key, name, _ in self.installer.registry_entries()}
        for kind in FILE_KINDS:
            self.assertIn((f".{kind.extension}\\OpenWithProgids", f"{PROGID_PREFIX}.{kind.kind}"), keys)
            # No "shell\open\command": the user's editor stays the default action.
            self.assertFalse(any("ShellNew" in key or "shell" in key.lower() for key, _ in keys))

    def test_icons_live_under_the_user_profile(self) -> None:
        for kind in FILE_KINDS:
            path = self.installer.icon_file(kind.kind)
            self.assertTrue(str(path).startswith(str(Path(self.temp.name))))
            self.assertEqual(path.suffix, ".ico")


class LinuxInstallerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.home = Path(self.temp.name)
        self.runner = RecordingRunner()
        self.installer = make_installer("linux", home=self.home, runner=self.runner)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_mime_document_declares_both_types(self) -> None:
        document = self.installer.mime_xml()
        self.assertIn('xmlns="http://www.freedesktop.org/standards/shared-mime-info"', document)
        for kind in FILE_KINDS:
            self.assertIn(f'<mime-type type="{kind.mime_type}">', document)
            self.assertIn(f'<glob pattern="*.{kind.extension}"/>', document)
            self.assertIn(f'<icon name="{kind.mime_type.replace("/", "-")}"/>', document)
            self.assertIn('<sub-class-of type="text/plain"/>', document)
        self.assertTrue(document.rstrip().endswith("</mime-info>"))

    def test_install_writes_theme_icons_and_refreshes_databases(self) -> None:
        result = self.installer.install()
        self.assertEqual(result.platform, "linux")
        mime_file = self.installer.mime_file
        self.assertTrue(mime_file.exists())
        self.assertEqual(mime_file.read_text(encoding="utf-8"), self.installer.mime_xml())

        for kind in FILE_KINDS:
            name = kind.mime_type.replace("/", "-")
            for size in THEME_SIZES:
                icon = self.installer.icon_root / f"{size}x{size}" / "mimetypes" / f"{name}.png"
                self.assertEqual(_png_size(icon.read_bytes()), (size, size))
            scalable = self.installer.icon_root / "scalable" / "mimetypes" / f"{name}.svg"
            self.assertTrue(scalable.exists())

        ran = {call[0] for call in self.runner.calls}
        self.assertEqual(ran, {"update-mime-database", "gtk-update-icon-cache"})
        self.assertTrue(self.installer.status()["installed"])

    def test_install_is_idempotent(self) -> None:
        self.installer.install()
        self.assertEqual(self.installer.install().changed, [])

    def test_uninstall_removes_every_file(self) -> None:
        self.installer.install()
        result = self.installer.uninstall()
        self.assertFalse(self.installer.mime_file.exists())
        for kind in FILE_KINDS:
            name = kind.mime_type.replace("/", "-")
            self.assertFalse((self.installer.icon_root / "scalable" / "mimetypes" / f"{name}.svg").exists())
        self.assertTrue(result.changed)
        self.assertFalse(self.installer.status()["installed"])

    def test_dry_run_writes_nothing(self) -> None:
        result = self.installer.install(dry_run=True)
        self.assertTrue(result.dry_run)
        self.assertTrue(result.changed)
        self.assertFalse(self.installer.mime_file.exists())
        self.assertEqual(self.runner.calls, [])


class PublicApiTests(unittest.TestCase):
    def test_module_level_helpers_honour_the_home_argument(self) -> None:
        with tempfile.TemporaryDirectory() as name:
            home = Path(name)
            self.assertFalse(status(system="macos", home=home)["installed"])
            result = install(system="linux", home=home, runner=RecordingRunner())
            self.assertEqual(result.platform, "linux")
            uninstall(system="linux", home=home, runner=RecordingRunner())

    def test_cli_prints_asset_paths(self) -> None:
        import contextlib
        import io

        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            self.assertEqual(cli.main(["assets", "--json", "--format", "svg", "--kind", "mcl"]), 0)
        payload = json.loads(buffer.getvalue())
        self.assertEqual(payload, [{"kind": "mcl", "format": "svg", "variant": "color", "path": str(svg_path("mcl"))}])

    def test_cli_reports_installed_state(self) -> None:
        import contextlib
        import io

        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            self.assertEqual(cli.main(["status"]), 0)
        self.assertIn("file types:", buffer.getvalue())


if __name__ == "__main__":
    unittest.main()
