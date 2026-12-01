"""Compile every golden case and print a short consistency report.

This is intentionally a smoke runner, not a replacement for pytest.  It only
needs the public `mcl_sdk` package and is safe to run from a checkout:

    python tests/run_golden_cases.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) in sys.path:
    sys.path.remove(str(SRC))
sys.path.insert(0, str(SRC))

from mcl_sdk.application.compiler.orchestrator import CompileOrchestrator  # noqa: E402
from mcl_sdk.infrastructure.qa.diff_analyzer import DiffAnalyzer  # noqa: E402
from mcl_sdk.infrastructure.qa.golden_case_runner import GoldenCaseRunner  # noqa: E402


def main() -> int:
    runner = GoldenCaseRunner(CompileOrchestrator(), DiffAnalyzer())
    results = runner.run_suite(str(ROOT / "src" / "mcl_sdk" / "golden_cases"), "2.0.0", "strict")
    if not results:
        print("No golden cases found.")
        return 0
    failed = [item for item in results if item.get("diffs")]
    print(f"Compiled {len(results)} golden cases; {len(failed)} with diffs.")
    for item in failed:
        print(f"  {item['file_path']}: {len(item['diffs'])} diff(s)")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
