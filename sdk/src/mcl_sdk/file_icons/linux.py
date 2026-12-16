"""Linux: a shared-mime-info package plus hicolor theme icons.

The desktop reads file icons from the icon theme, named after the MIME type, and
resolves an extension to a MIME type through shared-mime-info.  Both databases
have a per-user location, so installing is a plain file copy followed by
``update-mime-database`` and ``gtk-update-icon-cache``.
"""

from __future__ import annotations

from xml.sax.saxutils import escape

from ._base import BaseFileIcons
from .catalog import FILE_KINDS, PNG_SIZES, icon_path, svg_path
from .installer import InstallResult

#: Icon sizes installed into the hicolor theme (the theme handles the rest).
THEME_SIZES = (16, 24, 32, 48, 64, 128, 256, 512)


class LinuxFileIcons(BaseFileIcons):
    platform = "linux"

    @property
    def data_home(self):
        return self.home / ".local" / "share"

    @property
    def mime_file(self):
        return self.data_home / "mime" / "packages" / "mcl-sdk-file-icons.xml"

    @property
    def icon_root(self):
        return self.data_home / "icons" / "hicolor"

    def mime_xml(self) -> str:
        """The shared-mime-info document declaring both source types."""
        lines = [
            '<?xml version="1.0" encoding="UTF-8"?>',
            '<mime-info xmlns="http://www.freedesktop.org/standards/shared-mime-info">',
        ]
        for kind in FILE_KINDS:
            lines += [
                f'  <mime-type type="{kind.mime_type}">',
                f"    <comment>{escape(kind.display_name)}</comment>",
                f"    <comment xml:lang=\"zh_CN\">{escape(kind.display_name)}</comment>",
                f'    <icon name="{_icon_name(kind.mime_type)}"/>',
                f'    <glob pattern="{kind.glob}"/>',
                '    <sub-class-of type="text/plain"/>',
                "  </mime-type>",
            ]
        lines.append("</mime-info>")
        return "\n".join(lines) + "\n"

    def install(self, *, dry_run: bool = False) -> InstallResult:
        changed: list[str] = []
        if dry_run:
            return self.result(
                "install",
                [str(self.mime_file)] + [str(path) for path in self._theme_paths()],
                dry_run=True,
            )
        self.write_file(self.mime_file, self.mime_xml(), changed)
        for source, target in self._theme_sources:
            self.copy_asset(source, target, changed)
        self._refresh_databases()
        return self.result("install", changed)

    def uninstall(self) -> InstallResult:
        changed: list[str] = []
        self.remove(self.mime_file, changed)
        for _, target in self._theme_sources:
            self.remove(target, changed)
        for directory in (self.icon_root / "scalable" / "mimetypes",):
            if directory.exists() and not any(directory.iterdir()):
                self.remove(directory, changed)
        self._refresh_databases()
        return self.result("uninstall", changed)

    def status(self) -> dict[str, object]:
        return {
            "platform": self.platform,
            "installed": self.mime_file.exists(),
            "location": str(self.mime_file),
            "registered_types": [kind.mime_type for kind in FILE_KINDS],
        }

    # -- helpers ---------------------------------------------------------
    @property
    def _theme_sources(self) -> list[tuple]:
        pairs = []
        for kind in FILE_KINDS:
            name = _icon_name(kind.mime_type)
            for size in THEME_SIZES:
                if size not in PNG_SIZES:
                    continue
                pairs.append(
                    (
                        icon_path(kind.kind, "png", size),
                        self.icon_root / f"{size}x{size}" / "mimetypes" / f"{name}.png",
                    )
                )
            pairs.append(
                (
                    svg_path(kind.kind),
                    self.icon_root / "scalable" / "mimetypes" / f"{name}.svg",
                )
            )
        return pairs

    def _theme_paths(self) -> list:
        return [target for _, target in self._theme_sources]

    def _refresh_databases(self) -> None:
        self.run(["update-mime-database", str(self.data_home / "mime")])
        self.run(["gtk-update-icon-cache", "-f", "-t", str(self.icon_root)])


def _icon_name(mime_type: str) -> str:
    """Icon theme name for a MIME type: ``text/x-mcl`` → ``text-x-mcl``."""
    return mime_type.replace("/", "-")


__all__ = ["LinuxFileIcons", "THEME_SIZES"]
