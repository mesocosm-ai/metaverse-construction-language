#!/usr/bin/env python3
"""Validate release inputs before a tag is published.

Checks that the version numbers, the changelog, and the documented baseline all
agree, so a mismatched tag cannot produce artifacts that disagree with the
repository. Run manually, from CI, and from the release workflow.

Usage::

    python scripts/check_release.py                 # verify the tree
    python scripts/check_release.py --tag v0.7.0    # also require the tag to match
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SDK_PYPROJECT = ROOT / "sdk" / "pyproject.toml"
SDK_CHANGELOG = ROOT / "sdk" / "CHANGELOG.md"
BROWSER_PACKAGE = ROOT / "browser" / "package.json"
SCOPE_DOC = ROOT / "docs" / "open-source-scope.md"


def read_sdk_version() -> str:
    text = SDK_PYPROJECT.read_text(encoding="utf-8")
    match = re.search(r'^version\s*=\s*"([^"]+)"', text, re.MULTILINE)
    return match.group(1) if match else ""


def read_browser_version() -> str:
    text = BROWSER_PACKAGE.read_text(encoding="utf-8")
    match = re.search(r'^\s*"version"\s*:\s*"([^"]+)"', text, re.MULTILINE)
    return match.group(1) if match else ""


def changelog_versions() -> list[str]:
    text = SDK_CHANGELOG.read_text(encoding="utf-8")
    return re.findall(r"^##\s+([0-9][^\s—]*)", text, re.MULTILINE)


def scope_versions() -> dict[str, str]:
    """Read the version baseline table from the public-release scope document."""
    if not SCOPE_DOC.is_file():
        return {}
    versions: dict[str, str] = {}
    for line in SCOPE_DOC.read_text(encoding="utf-8").splitlines():
        match = re.match(r"\|\s*`([^`]+)`\s*\|\s*([0-9][^|\s]*)\s*\|", line)
        if match:
            versions[match.group(1)] = match.group(2)
    return versions


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate release inputs")
    parser.add_argument("--tag", default="", help="release tag to require, e.g. v0.7.0")
    args = parser.parse_args(argv)

    problems: list[str] = []
    sdk_version = read_sdk_version()
    browser_version = read_browser_version()

    if not sdk_version:
        problems.append(f"{SDK_PYPROJECT.relative_to(ROOT)} has no version")
    if not browser_version:
        problems.append(f"{BROWSER_PACKAGE.relative_to(ROOT)} has no version")

    documented = scope_versions()
    if documented:
        if documented.get("mcl-sdk") and documented["mcl-sdk"] != sdk_version:
            problems.append(
                f"docs/open-source-scope.md records mcl-sdk {documented['mcl-sdk']}, "
                f"but sdk/pyproject.toml says {sdk_version}"
            )
        if documented.get("@mcl/browser-renderer") and documented["@mcl/browser-renderer"] != browser_version:
            problems.append(
                "docs/open-source-scope.md records @mcl/browser-renderer "
                f"{documented['@mcl/browser-renderer']}, but browser/package.json says {browser_version}"
            )

    entries = changelog_versions()
    if sdk_version and sdk_version not in entries:
        problems.append(f"sdk/CHANGELOG.md has no '## {sdk_version}' section")
    if entries and sdk_version and entries[0] != sdk_version:
        problems.append(
            f"sdk/CHANGELOG.md lists {entries[0]} first, but the SDK version is {sdk_version}"
        )

    if args.tag:
        tag = args.tag.strip()
        if not re.fullmatch(r"v\d+\.\d+\.\d+", tag):
            problems.append(f"tag {tag!r} is not of the form v<major>.<minor>.<patch>")
        elif tag != f"v{sdk_version}":
            problems.append(f"tag {tag!r} does not match sdk version {sdk_version!r} (expected v{sdk_version})")

    if problems:
        for problem in problems:
            print(problem, file=sys.stderr)
        print(f"{len(problems)} release check problem(s)", file=sys.stderr)
        return 1

    print(f"release inputs agree: mcl-sdk {sdk_version}, @mcl/browser-renderer {browser_version}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
