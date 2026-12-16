#!/usr/bin/env python3
"""Check what `npm pack` would publish for the browser renderer.

The renderer package has no runtime files outside `dist/`, so anything else in
the tarball is a packaging mistake: source, tests, benchmarks, or build config
leaking into a published version.

Usage::

    python scripts/check_npm_tarball.py            # from the repository root
    python scripts/check_npm_tarball.py --pack-dir browser

Requires `npm` on PATH and a completed `npm run build` (the tarball must contain
`dist/`).
"""

from __future__ import annotations

import argparse
import json
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]

# Files npm always includes when present; anything else must be built output.
ALWAYS_ALLOWED = {"package.json", "README.md", "LICENSE", "LICENCE", "NOTICE"}
BUILT_PREFIX = "dist/"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check the publishable npm tarball")
    parser.add_argument(
        "--pack-dir",
        default="browser",
        help="directory holding package.json (default: browser)",
    )
    args = parser.parse_args(argv)

    pack_dir = (ROOT / args.pack_dir).resolve()
    if not (pack_dir / "package.json").is_file():
        print(f"no package.json in {pack_dir}", file=sys.stderr)
        return 1

    raw = subprocess.check_output(
        ["npm", "pack", "--dry-run", "--json"], cwd=pack_dir, text=True
    )
    data = json.loads(raw)[0]
    files = [item["path"] for item in data["files"]]
    problems: list[str] = []

    unexpected = [
        name
        for name in files
        if not name.startswith(BUILT_PREFIX) and name not in ALWAYS_ALLOWED
    ]
    if unexpected:
        shown = ", ".join(sorted(unexpected)[:10])
        problems.append(f"{len(unexpected)} file(s) should not be published: {shown}")

    if not any(name.startswith(BUILT_PREFIX) for name in files):
        problems.append(f"the tarball has no {BUILT_PREFIX} output; run npm run build first")

    package = json.loads((pack_dir / "package.json").read_text(encoding="utf-8"))
    if package.get("license") != "MIT":
        problems.append("package.json must declare \"license\": \"MIT\"")
    if not package.get("files"):
        problems.append("package.json must declare a \"files\" allowlist")

    if problems:
        for problem in problems:
            print(problem, file=sys.stderr)
        print(f"{len(problems)} npm packaging problem(s)", file=sys.stderr)
        return 1

    print(
        f"npm tarball ok: {len(files)} files, "
        f"{round(data.get('size', 0) / 1024, 1)} kB packed, "
        f"version {package.get('version')}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
