"""Canonical description of the `.mcl` / `.mcs` file types and their artwork."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

ASSET_DIR = Path(__file__).resolve().parent / "assets"

PNG_SIZES = (16, 24, 32, 48, 64, 128, 256, 512, 1024)
ICNS_SIZES = (16, 32, 64, 128, 256, 512, 1024)
ICO_SIZES = (16, 24, 32, 48, 64, 128, 256)
SVG_VARIANTS = ("color", "mono", "reverse")


@dataclass(frozen=True)
class FileKind:
    """One source language and the operating-system identity it claims.

    `uti` is the reverse-DNS identifier shared by every host that installs the
    icons; hosts must reuse it so a file keeps one identity and one icon no
    matter which product registered the type first.
    """

    kind: str
    extension: str
    uti: str
    mime_type: str
    display_name: str
    description: str

    @property
    def glob(self) -> str:
        return f"*.{self.extension}"


FILE_KINDS: tuple[FileKind, ...] = (
    FileKind(
        kind="mcl",
        extension="mcl",
        uti="im.mesocosm.mcl",
        mime_type="text/x-mcl",
        display_name="MCL Page",
        description="MCL page source: declarative view, style, and page script",
    ),
    FileKind(
        kind="mcs",
        extension="mcs",
        uti="im.mesocosm.mcs",
        mime_type="text/x-mcs",
        display_name="MCS Service",
        description="MCS service source: methods, data, and schedules",
    ),
)


def kind_for(extension: str) -> FileKind:
    """Return the file kind for an extension (with or without a leading dot)."""
    normalized = extension.lstrip(".").lower()
    for item in FILE_KINDS:
        if item.extension == normalized:
            return item
    raise KeyError(f"no file icon for extension {extension!r}")


def asset_root() -> Path:
    """Directory that holds the shipped icon artwork."""
    return ASSET_DIR


def svg_path(kind: str, variant: str = "color") -> Path:
    """Path of a vector source (`color`, `mono`, or `reverse`)."""
    if variant not in SVG_VARIANTS:
        raise ValueError(f"unknown icon variant {variant!r}; expected one of {SVG_VARIANTS}")
    suffix = "" if variant == "color" else f"-{variant}"
    path = ASSET_DIR / "svg" / f"{kind}{suffix}.svg"
    if not path.exists():
        raise FileNotFoundError(path)
    return path


def icon_path(kind: str, format: str = "png", size: int | None = None) -> Path:
    """Path of a raster icon.

    `format` is one of `png`, `icns`, or `ico`.  `size` selects a PNG size and
    is required for (and only valid with) `png`.
    """
    if format == "png":
        if size is None:
            raise ValueError("a PNG icon needs a size")
        if size not in PNG_SIZES:
            raise ValueError(f"unsupported PNG size {size}; expected one of {PNG_SIZES}")
        path = ASSET_DIR / "png" / f"{kind}-{size}.png"
    elif format in {"icns", "ico"}:
        if size is not None:
            raise ValueError(f"{format} icons carry every size; drop the size argument")
        path = ASSET_DIR / format / f"{kind}.{format}"
    else:
        raise ValueError(f"unknown icon format {format!r}; expected png, icns, or ico")
    if not path.exists():
        raise FileNotFoundError(path)
    return path
