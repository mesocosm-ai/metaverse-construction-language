#!/usr/bin/env python3
"""Check the tracked tree for artifacts, secrets, host content, and bad links."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

FORBIDDEN_PATHS = [
    (".DS_Store", re.compile(r"(^|/)\.DS_Store$")),
    ("backup file", re.compile(r"\.bak($|[._-])")),
    ("virtual environment", re.compile(r"(^|/)(\.venv[^/]*)/")),
    ("dependency directory", re.compile(r"(^|/)node_modules/")),
    ("cache directory", re.compile(r"(^|/)(__pycache__|\.pytest_cache|\.mypy_cache|\.ruff_cache)/")),
    ("packed or compiled artifact", re.compile(r"\.(tgz|tar\.gz|whl|egg|pyc|pyo|so|dylib)$")),
    ("private key", re.compile(r"(^|/)(id_rsa|id_ed25519|.*\.pem|.*\.key)$")),
    ("environment file", re.compile(r"(^|/)\.env(\.|$)")),
    ("build directory", re.compile(r"(^|/)dist/")),
    ("example Space data", re.compile(r"^examples/.+/data\.json$")),
    ("host plugin directory", re.compile(r"(^|/)dsh/")),
]

FORBIDDEN_TEXT = [
    ("local absolute path", re.compile(r"(?<![A-Za-z0-9_])/(?:Users|home)/[A-Za-z0-9_.-]+")),
    ("Windows user path", re.compile(r"[A-Za-z]:\\Users\\")),
    ("private key block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("AWS access key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("GitHub token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b")),
    ("GitHub fine-grained token", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b")),
    ("OpenAI-style key", re.compile(r"\bsk-[A-Za-z0-9]{20,}\b")),
    ("Slack token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b")),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("private host name", re.compile(r"\b(?:Portalis|Sigla)\b")),
    ("host plugin content", re.compile(r"\bDSH\b|DeepSeek Harness|mcl-dsh-plugin")),
    (
        "internal Space name",
        re.compile(r"\b(?:dev-workspace|seo-geo-hub|agent-chat|knowledge-base|runtime-lab)\b"),
    ),
]

SKIP_TEXT_PATHS = {
    "browser/package-lock.json",
    "LICENSE",
    "scripts/check_repo_hygiene.py",
}

LINK_RE = re.compile(r"!?\[[^\]]*\]\(([^)]+)\)")


def _tracked_files() -> list[Path]:
    output = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT)
    return [Path(item) for item in output.decode("utf-8").split("\0") if item]


def _without_code_blocks(text: str) -> str:
    output: list[str] = []
    fenced = False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
            continue
        if not fenced:
            output.append(line)
    return "\n".join(output)


def _iter_links(text: str):
    for match in LINK_RE.finditer(_without_code_blocks(text)):
        target = match.group(1).strip().strip("<>").strip()
        if not target or target.startswith("#"):
            continue
        if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", target):
            continue
        if target.startswith("/"):
            yield target, None
            continue
        path_part = target.split("#", 1)[0].split("?", 1)[0]
        if path_part:
            yield target, path_part


def main() -> int:
    errors: list[str] = []
    files = _tracked_files()

    for path in files:
        text_path = path.as_posix()
        for label, pattern in FORBIDDEN_PATHS:
            if pattern.search(text_path):
                errors.append(f"{text_path}: forbidden tracked path ({label})")

    for path in files:
        relative = path.as_posix()
        if relative in SKIP_TEXT_PATHS:
            continue
        full = ROOT / path
        try:
            if full.stat().st_size > 2_000_000:
                continue
            text = full.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for label, pattern in FORBIDDEN_TEXT:
            for match in pattern.finditer(text):
                line = text.count("\n", 0, match.start()) + 1
                errors.append(f"{relative}:{line}: forbidden text ({label})")

        if full.suffix.lower() in {".md", ".markdown"}:
            for target, path_part in _iter_links(text):
                if path_part is None:
                    errors.append(f"{relative}: link must be relative, not root-absolute: {target}")
                    continue
                candidate = (full.parent / path_part).resolve()
                try:
                    candidate.relative_to(ROOT.resolve())
                except ValueError:
                    errors.append(f"{relative}: link escapes the repository: {target}")
                    continue
                if not candidate.exists():
                    errors.append(f"{relative}: broken relative link: {target}")

    if errors:
        print("\n".join(errors))
        print(f"\n{len(errors)} hygiene issue(s) in {len(files)} tracked files", file=sys.stderr)
        return 1
    print(f"OK: {len(files)} tracked files; no forbidden paths, secrets, host content, or broken local links")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
