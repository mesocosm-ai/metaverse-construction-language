"""The examples/ verification script is part of the default test suite."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path


def test_examples_verifier():
    repo_root = Path(__file__).resolve().parents[2]
    result = subprocess.run(
        [sys.executable, str(repo_root / "scripts" / "verify_examples.py")],
        cwd=repo_root,
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "verified 5 examples" in result.stdout
