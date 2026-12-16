#!/usr/bin/env python3
"""Check the tracked tree for artifacts, secrets, host content, and bad links."""

from __future__ import annotations

import argparse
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

# The patterns that also apply to an increment: everything the tree scan looks
# for except rules about content that only makes sense in a tracked file.
SECRET_ONLY = [
    (label, pattern)
    for label, pattern in FORBIDDEN_TEXT
    if label not in {"local absolute path", "Windows user path", "private host name", "host plugin content", "internal Space name"}
]


def _tracked_files() -> list[Path]:
    output = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT)
    return [Path(item) for item in output.decode("utf-8").split("\0") if item]


def _git(*args: str) -> str:
    return subprocess.check_output(
        ["git", *args], cwd=ROOT, text=True, errors="replace", stderr=subprocess.DEVNULL
    )


def _resolve_base(explicit: str) -> tuple[str, str]:
    """Return (base, description) for the increment scan, or ("", reason)."""
    if explicit:
        # An explicit base that does not resolve is a broken gate, not a clean
        # tree: CI would otherwise pass while scanning nothing at all.
        try:
            resolved = _git("rev-parse", "--verify", "--quiet", f"{explicit}^{{commit}}").strip()
        except subprocess.CalledProcessError:
            resolved = ""
        if not resolved:
            raise SystemExit(
                f"cannot scan the increment: {explicit!r} is not a commit in this clone"
            )
        return explicit, f"the requested base {explicit}"
    if _git("rev-parse", "--verify", "--quiet", "HEAD^").strip():
        return "HEAD^", "the previous commit"
    return "", "no parent commit; the increment scan is skipped on the first commit"


def check_increment(base: str) -> list[str]:
    """Scan only the added lines of the increment for secret-shaped strings.

    The whole-tree scan is a superset of committed content, but it reports a
    pre-existing violation forever and says nothing about *this* push. Running
    the same patterns over added lines catches a key the moment it is introduced
    and names the file and line that introduced it.

    Each commit is diffed against its own parent rather than diffing the range
    as a whole. A key added in one commit and deleted in a later one nets out to
    nothing in `base..HEAD`, yet it is in the history of the push and has to be
    treated as leaked.
    """
    errors: list[str] = []
    commits = _git("rev-list", "--reverse", f"{base}..HEAD").split()
    for commit in commits:
        diff = _git("show", "--unified=0", "--no-color", "--format=%h %s", commit)
        current = ""
        line_number = 0
        for line in diff.splitlines():
            if line.startswith("+++ b/"):
                current = line[6:]
                continue
            if line.startswith("@@"):
                match = re.match(r"^@@ -\d+(?:,\d+)? \+(\d+)", line)
                line_number = int(match.group(1)) if match else 0
                continue
            if not line.startswith("+") or line.startswith("+++"):
                continue
            added = line[1:]
            for label, pattern in SECRET_ONLY:
                if pattern.search(added):
                    errors.append(
                        f"{current}:{line_number}: forbidden text added in {commit[:9]} ({label})"
                    )
            line_number += 1

    for commit in _git("log", "--format=%H %s", f"{base}..HEAD").splitlines():
        for label, pattern in SECRET_ONLY:
            if pattern.search(commit):
                errors.append(f"commit {commit[:40]}: forbidden text in the message ({label})")
    return errors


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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Check the tracked tree and/or the pushed increment for hygiene problems"
    )
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument(
        "--tree-only",
        action="store_true",
        help="only scan the tracked tree",
    )
    scope.add_argument(
        "--increment-only",
        action="store_true",
        help="only scan the added lines and commit messages of the increment",
    )
    parser.add_argument(
        "--increment-base",
        default="",
        help="scan BASE..HEAD for new secrets instead of the parent commit "
        "(default: the parent commit of HEAD)",
    )
    args = parser.parse_args(argv)

    errors: list[str] = []
    files = _tracked_files()

    if not args.increment_only:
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

    increment_note = ""
    if not args.tree_only:
        base, description = _resolve_base(args.increment_base)
        if base:
            errors.extend(check_increment(base))
            increment_note = f"; increment scanned against {description}"
        else:
            increment_note = f"; {description}"

    if errors:
        print("\n".join(errors))
        where = f"{len(files)} tracked files" if not args.increment_only else "the increment"
        print(f"\n{len(errors)} hygiene issue(s) in {where}", file=sys.stderr)
        return 1
    if args.increment_only:
        print(f"OK: no new secrets, host content, or machine paths{increment_note}")
    else:
        print(
            f"OK: {len(files)} tracked files; no forbidden paths, secrets, host content, "
            f"or broken local links{increment_note}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
