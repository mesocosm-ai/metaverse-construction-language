"""Report which methods each Space can run on the structured interpreter.

Compiles every Space under a spaces root in ``strict`` mode and lists the
methods that the interpreter cannot represent.  This is the input for the
Runtime V2 migration table: a Space with unsupported methods either stays in
``compat`` (structured where possible, legacy ``exec`` otherwise) or moves to
``strict`` once the gaps are closed.

    python sdk/bench/capability_audit.py --spaces-root ~/mcl-spaces
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from mcl_sdk.server.runtime import ReferenceRuntime
from mcl_sdk.server.spaces import ReferenceSpaces


def audit_space(runtime: ReferenceRuntime, spaces: ReferenceSpaces, space_id: str, *, compat_imports: bool = False) -> dict:
    space = spaces.get(space_id)
    if space is None:
        return {"space": space_id, "error": "SPACE_NOT_FOUND"}
    # Force strict mode for the audit without touching the Space manifest.
    object.__setattr__(space, "runtime_mode", "strict")
    started = runtime.compile(space)
    snapshot = runtime.snapshot_repo.get(runtime.latest_snapshot.get(space.ref.path, ""))
    merged: dict = {}
    def collect(snapshot) -> None:
        for method in (getattr(snapshot, "executable_artifacts", None) or {}).get("methods", []):
            merged[(getattr(method, "namespace", "service"), getattr(method, "route", ""), method.method_name)] = method

    collect(snapshot)
    pages = list((space.page_index.pages if space.page_index else {}).keys())
    for route in pages:
        if route == "/":
            continue
        runtime.page_artifact(space, route, reset_state=False)
        page_snapshot = runtime.snapshot_repo.get(runtime.route_snapshots.get((space.ref.path, route), ""))
        collect(page_snapshot)
    methods = list(merged.values())
    page_methods = [m for m in methods if getattr(m, "namespace", "") == "page"]
    service_methods = [m for m in methods if getattr(m, "namespace", "") != "page"]
    unsupported = [
        {
            "method": m.method_name,
            "namespace": getattr(m, "namespace", "service"),
            "route": getattr(m, "route", ""),
            "reasons": [reason.get("message") for reason in (getattr(m, "unsupported_reasons", None) or [])],
        }
        for m in methods
        if getattr(m, "execution_mode", "") == "unsupported"
    ]
    diagnostics = [item for item in (started.get("diagnostics") or []) if str(item.get("code", "")).startswith("MCL-DISPATCH")]
    capability_methods = [
        {
            "method": m.method_name,
            "capabilities": list(getattr(m, "required_capabilities", None) or []),
        }
        for m in methods
        if getattr(m, "required_capabilities", None)
    ]
    return {
        "space": space_id,
        "mode_used_for_audit": "strict",
        "compat_imports": bool(compat_imports),
        "page_methods": len(page_methods),
        "service_methods": len(service_methods),
        "structured": len([m for m in methods if getattr(m, "execution_mode", "") == "structured"]),
        "unsupported": len(unsupported),
        "unsupported_methods": unsupported,
        "capability_methods": capability_methods,
        "dispatch_diagnostics": diagnostics,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Structured-runtime capability audit")
    parser.add_argument("--spaces-root", default=str(Path.home() / "mcl-spaces"))
    parser.add_argument("--space", action="append", default=[], help="limit to these Space paths")
    parser.add_argument("--out", default="")
    parser.add_argument(
        "--compat-imports",
        action="store_true",
        help="enable the opt-in stdlib-to-port lowering while auditing",
    )
    args = parser.parse_args(argv)
    root = Path(args.spaces_root).expanduser()
    if not root.is_dir():
        print(f"spaces root not found: {root}", file=sys.stderr)
        return 2
    spaces = ReferenceSpaces(str(root))
    wanted = args.space or [space.path for space in spaces.list()]
    report = []
    for space_id in wanted:
        runtime = ReferenceRuntime(compat_imports=args.compat_imports)
        try:
            report.append(audit_space(runtime, spaces, space_id, compat_imports=args.compat_imports))
        except Exception as exc:  # noqa: BLE001 - report, do not abort the audit
            report.append({"space": space_id, "error": str(exc)})
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if args.out:
        output = Path(args.out).expanduser()
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
