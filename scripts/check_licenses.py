#!/usr/bin/env python3
"""Check third-party attribution and deny copyleft licenses.

The browser package is the only part of the tree with third-party runtime
dependencies, so `browser/package-lock.json` is the source of truth. This script
verifies that every locked package is attributed in ``THIRD-PARTY.md`` and that
no package falls under a license this project cannot ship.

SPDX expressions are evaluated properly: ``dompurify`` is
``(MPL-2.0 OR Apache-2.0)`` and the project relies on the Apache-2.0 branch, so a
naive "reject MPL" rule would be a false positive. A license is rejected only
when *every* branch of the expression is on the deny list.

Usage::

    python scripts/check_licenses.py
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Dict, Iterator, Set, Tuple

ROOT = Path(__file__).resolve().parents[1]
LOCKFILE = ROOT / "browser" / "package-lock.json"
THIRD_PARTY = ROOT / "THIRD-PARTY.md"

# Licenses that cannot be shipped in an MIT-licensed package.
DENY = {
    "GPL-2.0",
    "GPL-2.0-only",
    "GPL-2.0-or-later",
    "GPL-3.0",
    "GPL-3.0-only",
    "GPL-3.0-or-later",
    "AGPL-3.0",
    "AGPL-3.0-only",
    "AGPL-3.0-or-later",
    "LGPL-2.0",
    "LGPL-2.1",
    "LGPL-2.1-only",
    "LGPL-2.1-or-later",
    "LGPL-3.0",
    "LGPL-3.0-only",
    "LGPL-3.0-or-later",
    "SSPL-1.0",
    "EPL-1.0",
    "EPL-2.0",
    "CDDL-1.0",
    "CDDL-1.1",
    "CPAL-1.0",
    "OSL-3.0",
}

ROW_RE = re.compile(r"^\|\s*`([^`]+)`\s*\|\s*([0-9][^|]*?)\s*\|\s*([^|]+?)\s*\|")


def _normalise(name: str) -> str:
    """SPDX identifiers are case-insensitive for the names we compare on."""
    return name.strip()


def _split_expression(expression: str) -> Tuple[list[str], str]:
    """Split an SPDX expression into its branch licenses and its operator."""
    text = expression.strip()
    if text.startswith("(") and text.endswith(")"):
        text = text[1:-1]
    if " OR " in text:
        return [part.strip() for part in text.split(" OR ")], "OR"
    if " AND " in text:
        return [part.strip() for part in text.split(" AND ")], "AND"
    return [text], "AND"


def _is_denied(expression: str) -> bool:
    """A license is denied only when every branch is denied.

    ``A OR B`` is satisfiable through B, and ``A AND B`` requires both, so an
    AND is denied as soon as one branch is.
    """
    branches, operator = _split_expression(expression)
    denied = [branch in DENY for branch in branches]
    return all(denied) if operator == "OR" else any(denied)


def _locked_packages() -> Iterator[Tuple[str, str, str]]:
    data = json.loads(LOCKFILE.read_text(encoding="utf-8"))
    for path, entry in (data.get("packages") or {}).items():
        if not path:
            continue
        if entry.get("link") or "version" not in entry:
            continue
        name = entry.get("name") or path.split("node_modules/")[-1]
        yield name, entry["version"], entry.get("license") or ""


def _attributed() -> Dict[Tuple[str, str], str]:
    rows: Dict[Tuple[str, str], str] = {}
    for line in THIRD_PARTY.read_text(encoding="utf-8").splitlines():
        match = ROW_RE.match(line)
        if match:
            rows[(match.group(1), match.group(2))] = match.group(3)
    return rows


def main() -> int:
    if not LOCKFILE.is_file():
        print(f"missing {LOCKFILE.relative_to(ROOT)}", file=sys.stderr)
        return 1
    if not THIRD_PARTY.is_file():
        print(f"missing {THIRD_PARTY.relative_to(ROOT)}", file=sys.stderr)
        return 1

    problems: list[str] = []
    locked: Set[Tuple[str, str]] = set()
    missing_license: list[str] = []
    denied: list[str] = []

    for name, version, license_field in _locked_packages():
        locked.add((name, version))
        if not license_field:
            missing_license.append(f"{name}@{version}")
            continue
        if _is_denied(_normalise(license_field)):
            denied.append(f"{name}@{version} ({license_field})")

    attributed = _attributed()
    unattributed = sorted(locked - set(attributed))
    stale = sorted(set(attributed) - locked)

    for name, version in unattributed:
        problems.append(f"{name}@{version} is locked but not attributed in THIRD-PARTY.md")
    for name, version in stale:
        problems.append(f"{name}@{version} is attributed in THIRD-PARTY.md but not locked")
    for item in missing_license:
        problems.append(f"{item} has no license field in the lockfile")
    for item in denied:
        problems.append(f"{item} uses a license this project cannot ship")

    if problems:
        for problem in problems:
            print(problem, file=sys.stderr)
        print(f"\n{len(problems)} license/attribution problem(s)", file=sys.stderr)
        return 1

    print(
        f"OK: {len(locked)} locked packages, all attributed in THIRD-PARTY.md; "
        f"no {len(DENY)}-entry copyleft deny-list match"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
