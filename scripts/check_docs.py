#!/usr/bin/env python3
"""Check bilingual documentation pairs and the published install commands.

Two independent checks:

1. **Pairing** — a declared pair of translations must keep the same heading
   structure and link to each other. Only ``README.md`` and
   ``README.zh-CN.md`` are translations of each other; every other document is
   single-language, so pairs are listed explicitly rather than discovered.

2. **Install commands** — every shell command in a fenced `sh` block of the
   public landing documents must be one this repository can actually run. The
   registry install commands are normalized before comparison, so a README that
   quietly starts telling readers to ``pip install mcl-sdk`` before the package
   is published is caught as a mismatch with this file's allowlist.

Usage::

    python scripts/check_docs.py                 # both checks
    python scripts/check_docs.py --pairs-only
    python scripts/check_docs.py --commands-only
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Declared translations. Anything not listed here is single-language and is not
# required to have a twin.
PAIRS = (
    ("README.md", "README.zh-CN.md"),
)

# Documents a new user starts from; their shell blocks are the install path.
COMMAND_DOCS = (
    "README.md",
    "README.zh-CN.md",
)

HEADING_RE = re.compile(r"^(#{1,6})\s+\S")
FENCE_RE = re.compile(r"^(```+|~~~+)\s*(\S*)")

# Commands accepted verbatim in a landing document.
ALLOWED_COMMANDS = {
    "git clone https://github.com/mesocosm-ai/metaverse-construction-language.git",
    "cd metaverse-construction-language",
    "python3.11 -m venv .venv",
    ". .venv/bin/activate",
    "pip install -e 'sdk[dev]'",
    "python -c \"import mcl_sdk; print(mcl_sdk.__file__)\"",
    "python -m mcl_sdk.server --spaces-root examples --port 8765",
    "curl -s http://127.0.0.1:8765/api/space/spaces",
    "curl -s http://127.0.0.1:8765/api/space/spaces/hello/runtime/start",
    "python scripts/verify_examples.py",
    "pytest sdk -q",
    "python sdk/tests/run_golden_cases.py",
    "python scripts/generate-component-contract.py --check",
    "python scripts/generate-renderer-capability.py --check",
    "python scripts/check_repo_hygiene.py",
    "cd browser",
    "npm ci",
    "npm test",
    "npm run build",
}

# Commands whose arguments are free-form but whose shape is fixed.
PATTERNS = (
    (
        re.compile(
            r"^curl -s -X POST http://127\.0\.0\.1:8765/api/internal/mcl/invoke "
            r"-H 'content-type: application/json' "
            r"-d '\{\"workspaceId\":\"hello\",\"type\":\"TRIGGER_ACTION\","
            r"\"elementId\":\"hello_btn\",\"event\":\"click\"\}'$"
        ),
        "invoke curl",
    ),
)

# Commands that only work once the packages are on a registry. They are allowed
# in release documentation but must not appear in a landing document while the
# packages are unpublished.
REGISTRY_ONLY = (
    re.compile(r"^pip install mcl-sdk"),
    re.compile(r"^npm (?:install|i) @mcl/browser-renderer"),
)


def _headings(path: Path) -> list[int]:
    levels: list[int] = []
    in_fence = False
    for line in path.read_text(encoding="utf-8").splitlines():
        match = FENCE_RE.match(line)
        if match:
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        heading = HEADING_RE.match(line)
        if heading:
            levels.append(len(heading.group(1)))
    return levels


def check_pairs() -> list[str]:
    problems: list[str] = []
    for english_name, translated_name in PAIRS:
        english = ROOT / english_name
        translated = ROOT / translated_name
        for path in (english, translated):
            if not path.is_file():
                problems.append(f"{path.name}: declared translation is missing")
        if not (english.is_file() and translated.is_file()):
            continue

        english_levels = _headings(english)
        translated_levels = _headings(translated)
        if english_levels != translated_levels:
            problems.append(
                f"{english_name} and {translated_name} disagree on heading structure: "
                f"{len(english_levels)} vs {len(translated_levels)} headings"
            )

        english_text = english.read_text(encoding="utf-8")
        translated_text = translated.read_text(encoding="utf-8")
        if translated_name not in english_text:
            problems.append(f"{english_name} does not link to {translated_name}")
        if english_name not in translated_text:
            problems.append(f"{translated_name} does not link to {english_name}")
    return problems


def _shell_blocks(path: Path) -> list[tuple[int, list[str]]]:
    blocks: list[tuple[int, list[str]]] = []
    current: list[str] = []
    start = 0
    in_sh = False
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        match = FENCE_RE.match(line)
        if match:
            if not in_sh and match.group(2) in {"sh", "bash", "shell"}:
                in_sh = True
                start = number + 1
                current = []
            elif in_sh:
                in_sh = False
                blocks.append((start, current))
            continue
        if in_sh:
            current.append(line)
    return blocks


def _continuation_lines(lines: list[str]) -> list[str]:
    commands: list[str] = []
    pending = ""
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if pending:
            pending = f"{pending} {stripped}"
        else:
            pending = stripped
        if pending.endswith("\\"):
            pending = pending[:-1].strip()
            continue
        commands.append(pending)
        pending = ""
    if pending:
        commands.append(pending)
    return commands


def check_commands() -> list[str]:
    problems: list[str] = []
    for name in COMMAND_DOCS:
        path = ROOT / name
        if not path.is_file():
            problems.append(f"{name}: landing document is missing")
            continue
        for start, lines in _shell_blocks(path):
            for offset, command in enumerate(_continuation_lines(lines)):
                if command in ALLOWED_COMMANDS:
                    continue
                if any(pattern.match(command) for pattern, _ in PATTERNS):
                    continue
                if any(pattern.match(command) for pattern in REGISTRY_ONLY):
                    problems.append(
                        f"{name}:{start + offset}: '{command}' installs from a registry, "
                        "which is not available yet; point readers at the repository"
                    )
                    continue
                problems.append(
                    f"{name}:{start + offset}: unexpected command in a landing document: '{command}'"
                )
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check translations and published commands")
    parser.add_argument("--pairs-only", action="store_true")
    parser.add_argument("--commands-only", action="store_true")
    args = parser.parse_args(argv)

    problems: list[str] = []
    if not args.commands_only:
        problems.extend(check_pairs())
    if not args.pairs_only:
        problems.extend(check_commands())

    if problems:
        for problem in problems:
            print(problem, file=sys.stderr)
        print(f"\n{len(problems)} documentation problem(s)", file=sys.stderr)
        return 1

    checked = []
    if not args.commands_only:
        checked.append(f"{len(PAIRS)} translation pair(s)")
    if not args.pairs_only:
        checked.append(f"{len(COMMAND_DOCS)} landing document(s)")
    print("OK: " + " and ".join(checked) + " agree")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
