#!/usr/bin/env python3
"""A deliberately loose Markdown check for the tracked documentation.

This is not a style linter. It catches the mistakes that make a public page
break for a reader: unclosed code fences, headings that skip a level, and a
table whose delimiter row does not match its header. Style rules that would only
churn the tree (line length, emphasis used as a heading, inline HTML, repeated
headings inside a changelog) are off on purpose.

Usage::

    python scripts/check_markdown.py            # check every tracked .md file
    python scripts/check_markdown.py --quiet    # only print failures
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

FENCE_RE = re.compile(r"^(```+|~~~+)\s*(\S*)")
HEADING_RE = re.compile(r"^(#{1,6})\s+\S")
TABLE_SEPARATOR_RE = re.compile(r"^\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?\s*$")


def tracked_markdown() -> list[Path]:
    output = subprocess.check_output(["git", "ls-files", "-z", "*.md"], cwd=ROOT)
    return [Path(item) for item in output.decode("utf-8").split("\0") if item]


def _prose_lines(lines: list[str]) -> tuple[list[tuple[int, str]], list[str]]:
    """Return prose lines with their numbers, plus fence problems."""
    problems: list[str] = []
    prose: list[tuple[int, str]] = []
    open_marker: str | None = None
    open_line = 0
    for number, line in enumerate(lines, start=1):
        match = FENCE_RE.match(line)
        if match:
            marker = match.group(1)
            if open_marker is None:
                open_marker = marker
                open_line = number
            elif marker.startswith(open_marker[0]) and len(marker) >= len(open_marker):
                open_marker = None
            continue
        if open_marker is None:
            prose.append((number, line))
    if open_marker is not None:
        problems.append(f"code fence opened on line {open_line} is never closed")
    return prose, problems


def check_file(path: Path) -> list[str]:
    problems: list[str] = []
    text = path.read_text(encoding="utf-8")
    if not text.endswith("\n"):
        problems.append("missing a trailing newline")

    prose, fence_problems = _prose_lines(text.splitlines())
    problems.extend(fence_problems)

    previous_level = 0
    previous_line = 0
    for number, line in prose:
        match = HEADING_RE.match(line)
        if not match:
            continue
        level = len(match.group(1))
        if previous_level and level > previous_level + 1:
            problems.append(
                f"line {number}: heading jumps from level {previous_level} "
                f"(line {previous_line}) to level {level}"
            )
        previous_level = level
        previous_line = number

    for index, (number, line) in enumerate(prose):
        if not line.lstrip().startswith("|") or index + 1 >= len(prose):
            continue
        next_number, next_line = prose[index + 1]
        if next_number != number + 1 or not TABLE_SEPARATOR_RE.match(next_line):
            continue
        header_columns = len(line.strip().strip("|").split("|"))
        delimiter_columns = len(next_line.strip().strip("|").split("|"))
        if header_columns != delimiter_columns:
            problems.append(
                f"line {number}: table header has {header_columns} columns but the "
                f"delimiter row has {delimiter_columns}"
            )

    return [f"{path.as_posix()}:{problem}" for problem in problems]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Loose Markdown check")
    parser.add_argument("--quiet", action="store_true", help="only print failures")
    args = parser.parse_args(argv)

    files = tracked_markdown()
    problems: list[str] = []
    for path in files:
        problems.extend(check_file(path))

    if problems:
        for problem in problems:
            print(problem, file=sys.stderr)
        print(f"\n{len(problems)} Markdown problem(s) in {len(files)} files", file=sys.stderr)
        return 1

    if not args.quiet:
        print(f"OK: {len(files)} Markdown files; fences, heading levels, and tables are well formed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
