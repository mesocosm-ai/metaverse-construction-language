#!/usr/bin/env python3
"""Generate the renderer-neutral component contract artifacts.

    python scripts/generate-component-contract.py
    python scripts/generate-component-contract.py --check

Artifacts:
    contracts/components.json
    browser/src/render/componentContract.generated.ts

The Python registry is the single source of truth.  Run this script after
changing it and commit both generated files.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SDK_SRC = ROOT / "sdk" / "src"
if str(SDK_SRC) not in sys.path:
    sys.path.insert(0, str(SDK_SRC))

from mcl_sdk.domain.parser.component_export import render_contract_json, render_contract_ts  # noqa: E402

TARGETS = (
    (ROOT / "contracts" / "components.json", render_contract_json),
    (ROOT / "browser" / "src" / "render" / "componentContract.generated.ts", render_contract_ts),
)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Generate component contract artifacts")
    parser.add_argument("--check", action="store_true", help="fail if generated files are stale")
    args = parser.parse_args(argv)

    stale = []
    for path, render in TARGETS:
        expected = render()
        if args.check:
            actual = path.read_text(encoding="utf-8") if path.is_file() else ""
            if actual != expected:
                stale.append(path)
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(expected, encoding="utf-8")
        print(f"wrote {path.relative_to(ROOT)}")

    if stale:
        for path in stale:
            print(f"stale: {path.relative_to(ROOT)}", file=sys.stderr)
        print("run: python scripts/generate-component-contract.py", file=sys.stderr)
        return 1
    if args.check:
        print("component contract artifacts are up to date")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
