#!/usr/bin/env python3
"""Generate the renderer capability matrix (T3).

    python scripts/generate-renderer-capability.py
    python scripts/generate-renderer-capability.py --check

Artifacts:
    contracts/renderer-capability.json
    browser/src/render/adapter/capabilityMatrix.generated.ts

The component registry is the single source of truth for component support.
Structural primitives and the adapter fallback policy live in
``mcl_sdk.domain.parser.capability_export``.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SDK_SRC = ROOT / "sdk" / "src"
if str(SDK_SRC) not in sys.path:
    sys.path.insert(0, str(SDK_SRC))

from mcl_sdk.domain.parser.capability_export import (  # noqa: E402
    render_capability_json,
    render_capability_ts,
)

TARGETS = (
    (ROOT / "contracts" / "renderer-capability.json", render_capability_json),
    (
        ROOT / "browser" / "src" / "render" / "adapter" / "capabilityMatrix.generated.ts",
        render_capability_ts,
    ),
)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Generate renderer capability artifacts")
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
        print("run: python scripts/generate-renderer-capability.py", file=sys.stderr)
        return 1
    if args.check:
        print("renderer capability artifacts are up to date")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
