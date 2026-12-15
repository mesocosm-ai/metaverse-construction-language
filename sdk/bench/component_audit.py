"""Component contract audit for a directory of Spaces.

Reports every built-in component used by each Space, the diagnostic codes that
touch components (``MCL-COMP-*``) and whether the existing pages would change
behaviour under the T2 contract.  Existing Spaces are expected to have zero
``MCL-COMP-*`` diagnostics because T2 only adds warning checks for built-ins and
all current usage matches the descriptors.

    PYTHONPATH=sdk/src python sdk/bench/component_audit.py --spaces-root ./examples
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

from mcl_sdk.domain.parser.registry import ComponentRegistry
from mcl_sdk.server.runtime import ReferenceRuntime
from mcl_sdk.server.spaces import ReferenceSpaces


def _item_code(item: Any) -> str:
    if isinstance(item, dict):
        return str(item.get("code") or "")
    return str(getattr(item, "code", "") or "")


def _walk_components(node: Any, counts: Counter) -> None:
    if not isinstance(node, dict):
        return
    name = node.get("componentName") or node.get("component_name")
    if name:
        counts[str(name)] += 1
    for child in node.get("children") or []:
        _walk_components(child, counts)


def audit_space(runtime: ReferenceRuntime, spaces: ReferenceSpaces, space_id: str) -> Dict[str, Any]:
    space = spaces.get(space_id)
    if space is None:
        return {"space": space_id, "error": "SPACE_NOT_FOUND"}
    started = runtime.compile(space)
    codes: Counter = Counter()
    for item in started.get("diagnostics") or []:
        codes[_item_code(item)] += 1
    components: Counter = Counter()
    _walk_components(started.get("ir_tree") or {}, components)
    pages: Dict[str, Any] = {}
    for route in list((space.page_index.pages if space.page_index else {}).keys()):
        if route == "/":
            continue
        artifact = runtime.page_artifact(space, route, reset_state=False)
        page_codes: Counter = Counter()
        for item in artifact.get("diagnostics") or []:
            page_codes[_item_code(item)] += 1
        page_components: Counter = Counter()
        _walk_components((artifact.get("artifact") or {}).get("ir_node") or {}, page_components)
        pages[route] = {
            "component_diagnostics": {
                code: count for code, count in sorted(page_codes.items()) if code.startswith("MCL-COMP")
            },
            "components": dict(sorted(page_components.items())),
        }
        components.update(page_components)
    return {
        "space": space_id,
        "components": dict(sorted(components.items())),
        "component_diagnostics": {
            code: count for code, count in sorted(codes.items()) if code.startswith("MCL-COMP")
        },
        "pages": pages,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Component contract audit")
    parser.add_argument("--spaces-root", default=str(Path.home() / "mcl-spaces"))
    parser.add_argument("--out", default="")
    args = parser.parse_args(argv)
    root = Path(args.spaces_root).expanduser().resolve()
    if not root.is_dir():
        print(f"spaces root not found: {root}")
        return 2
    spaces = ReferenceSpaces(str(root))
    report: List[Dict[str, Any]] = []
    for space in spaces.list():
        runtime = ReferenceRuntime()
        try:
            report.append(audit_space(runtime, spaces, space.path))
        except Exception as exc:  # noqa: BLE001 - report, do not abort
            report.append({"space": space.path, "error": str(exc)})
    payload = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "contract_version": ComponentRegistry.contract_table()["version"],
        "spaces": report,
    }
    if args.out:
        output = Path(args.out).expanduser()
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"wrote {output}")
    else:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
