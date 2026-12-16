#!/usr/bin/env python3
"""Check that `browser/dist` matches `browser/src`.

`browser/dist` is generated and git-ignored, so drift cannot be detected by
comparing against a committed copy. It can still be detected against the input:
`tsc` never deletes the output of a source file that was renamed or removed, and
`browser/package.json` publishes the whole `dist/` directory. An orphaned module
therefore ships to npm with no source behind it.

This runs after `npm run build` and fails on three things:

* a file in `dist/` with no counterpart in `src/` (a stale or orphaned output);
* a source file with no emitted `.js` or `.d.ts` (a silent build failure);
* a published entry point (`main`, `types`) that does not exist.

Usage::

    cd browser && npm run build
    python scripts/check_dist_build.py
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _expected_outputs(sources: list[Path], src: Path, dist: Path) -> set[Path]:
    """Map each source to the outputs tsc emits for it.

    Declaration files are inputs, not sources: `types.d.ts` keeps its name and
    emits no `.d.ts` of its own, so only `.ts` files that are not already
    declarations are treated as modules.
    """
    outputs: set[Path] = set()
    for source in sources:
        relative = source.relative_to(src)
        if relative.name.endswith(".d.ts"):
            outputs.add(dist / relative)
            continue
        # Strip only the final suffix: `componentContract.generated.ts` emits
        # `componentContract.generated.js`, not `componentContract.js`.
        base = relative.name[: -len(".ts")]
        parent = relative.parent
        outputs.add(dist / parent / f"{base}.js")
        outputs.add(dist / parent / f"{base}.d.ts")
    return outputs


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check that the build output matches the sources")
    parser.add_argument("--package-dir", default="browser", help="package directory (default: browser)")
    args = parser.parse_args(argv)

    package_dir = (ROOT / args.package_dir).resolve()
    src = package_dir / "src"
    dist = package_dir / "dist"
    package_json = package_dir / "package.json"
    if not package_json.is_file():
        print(f"no package.json in {package_dir}", file=sys.stderr)
        return 1
    if not src.is_dir():
        print(f"no src directory in {package_dir}", file=sys.stderr)
        return 1
    if not dist.is_dir():
        print(f"no dist directory in {package_dir}; run npm run build first", file=sys.stderr)
        return 1

    package = json.loads(package_json.read_text(encoding="utf-8"))
    sources = sorted(path for path in src.rglob("*.ts") if path.is_file())
    expected = _expected_outputs(sources, src, dist)
    actual = {path for path in dist.rglob("*") if path.is_file()}

    problems: list[str] = []

    orphans = sorted(actual - expected)
    for path in orphans:
        problems.append(f"{path.relative_to(ROOT)}: build output with no source file")

    missing = sorted(expected - actual)
    for path in missing:
        problems.append(f"{path.relative_to(ROOT)}: source has no matching build output")

    for field in ("main", "types"):
        declared = str(package.get(field) or "")
        if not declared:
            problems.append(f"package.json declares no \"{field}\" entry point")
            continue
        if not (package_dir / declared).is_file():
            problems.append(f"package.json \"{field}\" points at a missing file: {declared}")

    if problems:
        for problem in problems:
            print(problem, file=sys.stderr)
        print(f"\n{len(problems)} build-output problem(s); stale output ships to npm", file=sys.stderr)
        print("run: rm -rf browser/dist && npm --prefix browser run build", file=sys.stderr)
        return 1

    print(f"OK: {len(sources)} sources produced {len(actual)} build files with no orphans")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
