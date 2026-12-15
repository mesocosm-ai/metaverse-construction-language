"""Differential audit: structured runtime vs the legacy ``exec`` path.

Two layers:

* **Static** — compile every method of every Space in strict mode, with and
  without the opt-in capability lowering, and report supported/unsupported
  methods, required ports and reasons.  Nothing is executed.
* **Dynamic** — optionally run read-only cases from a JSON file on two
  isolated copies (strict vs legacy), apply the state patches and compare the
  normalized method result, error code, final page state and data patch.

The script also records a SHA-256 map of every Space's sources before and after
the run, proving the SDK did not modify any Space.

    PYTHONPATH=sdk/src python sdk/bench/differential_audit.py --spaces-root ./examples
    PYTHONPATH=sdk/src python sdk/bench/differential_audit.py --spaces-root ./examples \
        --cases ./cases.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Tuple

import kanban_harness
from capability_audit import audit_space
from mcl_sdk.server.runtime import ReferenceRuntime
from mcl_sdk.server.spaces import ReferenceSpaces


def _discover_spaces(root: Path) -> List[str]:
    """Space directories under ``root``; never hard-code a private corpus."""
    return sorted(space.path for space in ReferenceSpaces(str(root)).list())


def _source_hashes(root: Path, spaces: List[str]) -> Dict[str, str]:
    digests: Dict[str, str] = {}
    for space_id in spaces:
        space_root = root / space_id
        if not space_root.is_dir():
            continue
        digest = hashlib.sha256()
        for path in sorted(space_root.rglob("*")):
            if not path.is_file():
                continue
            relative = path.relative_to(space_root).as_posix()
            if relative == "data.json" or relative.startswith(".tmp/") or "__pycache__" in relative:
                continue
            if not (relative.endswith(".mcl") or relative.endswith(".mcs") or relative == "SPACE.md"):
                continue
            digest.update(relative.encode("utf-8"))
            digest.update(b"\0")
            digest.update(path.read_bytes())
            digest.update(b"\0")
        digests[space_id] = digest.hexdigest()
    return digests


def _static_report(spaces_root: Path, spaces: List[str], *, compat_imports: bool) -> List[Dict[str, Any]]:
    report = []
    for space_id in spaces:
        runtime = ReferenceRuntime(compat_imports=compat_imports)
        spaces = ReferenceSpaces(str(spaces_root))
        try:
            report.append(audit_space(runtime, spaces, space_id, compat_imports=compat_imports))
        except Exception as exc:  # noqa: BLE001 - report, do not abort
            report.append({"space": space_id, "error": str(exc)})
    return report


def _apply_patch(state: Dict[str, Any], patch: Any, removed: Any = None) -> Dict[str, Any]:
    merged = dict(state or {})
    merged.update(patch or {})
    for key in removed or []:
        merged.pop(str(key), None)
    return merged


_TIMESTAMP_RE = re.compile(r"\d{4}-\d{2}-\d{2}(?:[ T]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?)?")
_UUID_RE = re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b")
_HEX_ID_RE = re.compile(r"\b[0-9a-f]{32}\b")


def _normalize(value: Any) -> Any:
    """Drop timestamps/ids that legitimately differ between two sequential runs."""

    if isinstance(value, dict):
        return {key: _normalize(item) for key, item in value.items() if key not in {"_version"}}
    if isinstance(value, list):
        return [_normalize(item) for item in value]
    if isinstance(value, str):
        text = _TIMESTAMP_RE.sub("<timestamp>", value)
        text = _UUID_RE.sub("<uuid>", text)
        return _HEX_ID_RE.sub("<id>", text)
    return value


def _case_snapshot(response: Dict[str, Any], state: Dict[str, Any]) -> Dict[str, Any]:
    error = response.get("structuredError") or {}
    return {
        "isSuccess": bool(response.get("isSuccess")),
        "methodReturnData": _normalize(response.get("methodReturnData")),
        "errorCode": str(error.get("code") or ""),
        "finalState": _normalize(state),
        "dataPatch": _normalize(response.get("dataPatch") or {}),
        "stateRemovedKeys": sorted(str(key) for key in response.get("stateRemovedKeys") or []),
    }


def _run_dynamic_cases(
    source_space: Path,
    spaces_root: Path,
    *,
    runtime_mode: str,
    cases_spec: List[Tuple[str, Dict[str, Any]]],
) -> Dict[str, Any]:
    target = kanban_harness.prepare_space(source_space, spaces_root, runtime=runtime_mode, name=f"diff-{runtime_mode}")
    runtime = ReferenceRuntime(compat_imports=False)
    spaces = ReferenceSpaces(str(spaces_root))
    space = spaces.get(f"diff-{runtime_mode}")
    if space is None:
        return {"error": "SPACE_NOT_FOUND"}
    started = runtime.compile(space)
    state = dict(started.get("initial_state") or {})
    cases: Dict[str, Any] = {}
    for method, args in cases_spec:
        try:
            response = runtime.execute(space, method_name=method, args=args)
            state = _apply_patch(state, response.get("statePatch") or {}, response.get("stateRemovedKeys") or [])
            cases[method] = _case_snapshot(response, state)
        except Exception as exc:  # noqa: BLE001 - a case failure is data, not a crash
            cases[method] = {"error": f"{type(exc).__name__}: {exc}"}
    return {"mode": runtime_mode, "cases": cases}


def _compare(strict: Dict[str, Any], legacy: Dict[str, Any]) -> List[Dict[str, Any]]:
    divergences: List[Dict[str, Any]] = []
    strict_cases = strict.get("cases") or {}
    legacy_cases = legacy.get("cases") or {}
    for method in sorted(set(strict_cases) | set(legacy_cases)):
        left = strict_cases.get(method)
        right = legacy_cases.get(method)
        if left != right:
            divergences.append({"method": method, "strict": left, "legacy": right})
    return divergences


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Structured vs legacy differential audit")
    parser.add_argument("--spaces-root", default="examples")
    parser.add_argument("--cases", default="", help="JSON map: {space: [[method, args], ...]}")
    parser.add_argument("--out", default="")
    args = parser.parse_args(argv)
    root = Path(args.spaces_root).expanduser().resolve()
    if not root.is_dir():
        print(f"spaces root not found: {root}")
        return 2

    spaces = _discover_spaces(root)
    cases = {}
    if args.cases:
        raw_cases = json.loads(Path(args.cases).expanduser().read_text(encoding="utf-8"))
        cases = {
            str(space): [(str(method), dict(params or {})) for method, params in specs]
            for space, specs in (raw_cases or {}).items()
        }

    before = _source_hashes(root, spaces)
    report: Dict[str, Any] = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "spaces_root": str(root),
        "source_hashes_before": before,
        "static": {
            "default": _static_report(root, spaces, compat_imports=False),
            "compat_imports": _static_report(root, spaces, compat_imports=True),
        },
        "dynamic": {},
    }
    with tempfile.TemporaryDirectory(prefix="mcl-diff-") as workspace:
        for space_id in spaces:
            if space_id not in cases:
                continue
            source = root / space_id
            if not (source / "main.mcs").is_file():
                continue
            strict_root = Path(workspace) / f"{space_id}-strict"
            legacy_root = Path(workspace) / f"{space_id}-legacy"
            strict_root.mkdir()
            legacy_root.mkdir()
            strict = _run_dynamic_cases(
                source, strict_root, runtime_mode="strict", cases_spec=cases[space_id]
            )
            legacy = _run_dynamic_cases(
                source, legacy_root, runtime_mode="legacy", cases_spec=cases[space_id]
            )
            report["dynamic"][space_id] = {
                "strict": strict,
                "legacy": legacy,
                "divergences": _compare(strict, legacy),
            }
    after = _source_hashes(root, spaces)
    report["source_hashes_after"] = after
    report["sources_unchanged"] = before == after

    output = Path(args.out).expanduser() if args.out else Path(__file__).resolve().parent / "results" / f"differential-{datetime.now().strftime('%Y%m%d-%H%M')}.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    _print_summary(report)
    print(f"\nraw results: {output}")
    return 0 if report["sources_unchanged"] and not any(
        item.get("divergences") for item in report["dynamic"].values()
    ) else 1


def _print_summary(report: Dict[str, Any]) -> None:
    print(f"# Differential audit ({report['generated_at']})\n")
    for label, key in (("default", "default"), ("compat imports", "compat_imports")):
        print(f"## Static — {label}\n")
        print("| Space | structured / total | unsupported |")
        print("| :--- | ---: | ---: |")
        for row in report["static"][key]:
            total = int(row.get("structured") or 0) + int(row.get("unsupported") or 0)
            print(f"| {row.get('space')} | {row.get('structured')} / {total} | {row.get('unsupported')} |")
        print()
    print("## Dynamic (strict vs legacy)\n")
    print("| Space | cases | divergences |")
    print("| :--- | ---: | ---: |")
    for space, item in report["dynamic"].items():
        print(f"| {space} | {len((item.get('strict') or {}).get('cases') or {})} | {len(item.get('divergences') or [])} |")
    print(f"\nsources unchanged: {report['sources_unchanged']}")


if __name__ == "__main__":
    raise SystemExit(main())
