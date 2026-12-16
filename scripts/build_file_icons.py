#!/usr/bin/env python3
"""Regenerate the shipped `.mcl` / `.mcs` file-icon assets.

The vector sources live in ``sdk/src/mcl_sdk/file_icons/assets/svg``.  Every
raster asset the SDK ships is derived from them:

    png/<kind>-<size>.png      Linux hicolor theme sizes and ICO/ICNS payloads
    icns/<kind>.icns           macOS document icons (16 … 1024 px)
    ico/<kind>.ico             Windows document icons (16 … 256 px)

SVG rasterisation needs a headless Chromium build (the same one the browser
package already needs); the ICNS and ICO containers are written here with the
standard library so the result does not depend on `iconutil`/ImageMagick.

Usage::

    python scripts/build_file_icons.py            # regenerate
    python scripts/build_file_icons.py --check    # fail if the assets are stale
"""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "sdk" / "src" / "mcl_sdk" / "file_icons" / "assets"
SVG = ASSETS / "svg"
PNG = ASSETS / "png"
ICNS = ASSETS / "icns"
ICO = ASSETS / "ico"

KINDS = ("mcl", "mcs")
# Small sizes use the pixel-aligned 32×32 drawing, larger sizes the 256×256
# mark.  The switch matches the icon specification's own size rule.
SMALL_SOURCE_LIMIT = 32
PNG_SIZES = (16, 24, 32, 48, 64, 128, 256, 512, 1024)
# ICNS payload slots: (type code, pixel size).
ICNS_SLOTS = (
    ("icp4", 16),
    ("icp5", 32),
    ("icp6", 64),
    ("ic07", 128),
    ("ic08", 256),
    ("ic09", 512),
    ("ic10", 1024),
)
ICO_SIZES = (16, 24, 32, 48, 64, 128, 256)

CHROME_CANDIDATES = (
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "/usr/bin/google-chrome",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
    shutil.which("google-chrome") or "",
    shutil.which("chromium") or "",
    os.environ.get("CHROME_PATH", ""),
)


def source_for(kind: str, size: int) -> Path:
    suffix = "-small" if size <= SMALL_SOURCE_LIMIT else ""
    return SVG / f"{kind}{suffix}.svg"


def find_chrome() -> str:
    for candidate in CHROME_CANDIDATES:
        if candidate and Path(candidate).exists():
            return candidate
    raise SystemExit(
        "A Chromium-based browser is required to rasterise the SVG sources. "
        "Install Google Chrome or set CHROME_PATH."
    )


def render(chrome: str, svg: Path, size: int, out: Path) -> None:
    """Render one SVG at exactly `size` × `size` pixels with a transparent background."""
    with tempfile.TemporaryDirectory(prefix="mcl-file-icon-") as tmp:
        page = Path(tmp) / "page.html"
        page.write_text(
            "<!doctype html><html><head><meta charset='utf-8'><style>"
            "html,body{margin:0;padding:0;background:transparent;overflow:hidden}"
            f"img{{display:block;width:{size}px;height:{size}px}}"
            "</style></head><body>"
            f"<img src='{svg.resolve().as_uri()}' alt=''>"
            "</body></html>",
            encoding="utf-8",
        )
        result = subprocess.run(
            [
                chrome,
                "--headless",
                "--disable-gpu",
                "--hide-scrollbars",
                "--no-first-run",
                "--disable-extensions",
                "--force-device-scale-factor=1",
                "--default-background-color=00000000",
                f"--window-size={size},{size}",
                f"--user-data-dir={Path(tmp) / 'profile'}",
                f"--screenshot={out}",
                page.resolve().as_uri(),
            ],
            capture_output=True,
            text=True,
        )
        if result.returncode != 0 or not out.exists():
            raise SystemExit(f"failed to render {svg.name} at {size}px: {result.stderr.strip()}")
    if out.stat().st_size < 64:
        raise SystemExit(f"rendered {svg.name} at {size}px looks empty")


def write_icns(payloads: dict[int, Path], out: Path) -> None:
    """Write an ICNS container whose entries are PNG blobs."""
    body = bytearray()
    for code, size in ICNS_SLOTS:
        data = payloads[size].read_bytes()
        body += code.encode("ascii") + struct.pack(">I", len(data) + 8) + data
    out.write_bytes(b"icns" + struct.pack(">I", len(body) + 8) + bytes(body))


def write_ico(payloads: dict[int, Path], out: Path) -> None:
    """Write an ICO container whose entries are PNG blobs (Windows Vista+)."""
    header = struct.pack("<HHH", 0, 1, len(ICO_SIZES))
    directory = bytearray()
    blobs = bytearray()
    offset = len(header) + 16 * len(ICO_SIZES)
    for size in ICO_SIZES:
        data = payloads[size].read_bytes()
        directory += struct.pack(
            "<BBBBHHII",
            size % 256,  # 256 is encoded as 0
            size % 256,
            0,  # palette colours
            0,  # reserved
            1,  # colour planes
            32,  # bits per pixel
            len(data),
            offset,
        )
        blobs += data
        offset += len(data)
    out.write_bytes(header + bytes(directory) + bytes(blobs))


def build() -> int:
    chrome = find_chrome()
    PNG.mkdir(parents=True, exist_ok=True)
    ICNS.mkdir(parents=True, exist_ok=True)
    ICO.mkdir(parents=True, exist_ok=True)
    for kind in KINDS:
        rendered: dict[int, Path] = {}
        for size in PNG_SIZES:
            out = PNG / f"{kind}-{size}.png"
            render(chrome, source_for(kind, size), size, out)
            rendered[size] = out
        write_icns({size: rendered[size] for _, size in ICNS_SLOTS}, ICNS / f"{kind}.icns")
        write_ico({size: rendered[size] for size in ICO_SIZES}, ICO / f"{kind}.ico")
        print(f"built {kind}: {len(PNG_SIZES)} PNG, 1 ICNS, 1 ICO")
    return 0


def digest_tree() -> dict[str, str]:
    result: dict[str, str] = {}
    for directory in (PNG, ICNS, ICO):
        for path in sorted(directory.glob("*")):
            if path.is_file():
                result[path.relative_to(ASSETS).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return result


def check() -> int:
    problems: list[str] = []
    for kind in KINDS:
        for size in PNG_SIZES:
            path = PNG / f"{kind}-{size}.png"
            if not path.exists():
                problems.append(f"missing {path.relative_to(ASSETS)}")
                continue
            header = path.read_bytes()[:24]
            if header[:8] != b"\x89PNG\r\n\x1a\n":
                problems.append(f"not a PNG: {path.relative_to(ASSETS)}")
                continue
            width, height = struct.unpack(">II", header[16:24])
            if (width, height) != (size, size):
                problems.append(f"{path.relative_to(ASSETS)} is {width}×{height}, expected {size}×{size}")
        icns = ICNS / f"{kind}.icns"
        if not icns.exists() or icns.read_bytes()[:4] != b"icns":
            problems.append(f"missing or invalid {icns.relative_to(ASSETS)}")
        ico = ICO / f"{kind}.ico"
        if not ico.exists():
            problems.append(f"missing {ico.relative_to(ASSETS)}")
        else:
            reserved, kind_field, count = struct.unpack("<HHH", ico.read_bytes()[:6])
            if (reserved, kind_field, count) != (0, 1, len(ICO_SIZES)):
                problems.append(f"invalid ICO header: {ico.relative_to(ASSETS)}")
    if problems:
        print("\n".join(problems), file=sys.stderr)
        print(f"{len(problems)} file-icon asset problem(s)", file=sys.stderr)
        return 1
    print(f"OK: {len(digest_tree())} file-icon assets up to date")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="verify the shipped assets instead of rebuilding them")
    args = parser.parse_args()
    return check() if args.check else build()


if __name__ == "__main__":
    raise SystemExit(main())
