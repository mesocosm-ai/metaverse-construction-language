"""Pure helpers for filtering ``mcs`` inspection output by method name.

Inspection hosts pass the MCS source (and, for ACCESS mode, the compiled
signatures) in; this module owns option normalization, name selection and the
source slicing used when only a few methods are requested.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Tuple

from .source_document import InspectionError

_MCS_BOUNDARY = re.compile(r"^(def|schedule|poll)\s+([A-Za-z_][A-Za-z0-9_]*)\s*:")

_MCS_OPTION_ALIASES: Dict[str, str] = {
    "method": "method",
    "methods": "methods",
    "contains": "contains",
    "methodName": "method",
    "method_name": "method",
    "name": "method",
    "methodNames": "methods",
    "method_names": "methods",
    "names": "methods",
    "nameContains": "contains",
    "name_contains": "contains",
    "keyword": "contains",
    "query": "contains",
}

_VALID_MCS_OPTIONS = frozenset({"contains", "methods", "method"})


def normalize_mcs_options(raw: Any) -> Dict[str, Any]:
    """Normalize ``mcsOptions`` aliases into ``{methods, contains}``."""

    if raw is None or raw == {}:
        return {}
    if not isinstance(raw, dict):
        raise InspectionError(
            "MCS_OPTIONS_INVALID",
            "mcsOptions must be an object.",
            hint='Pass mcsOptions as an object, e.g. {"method": "list_tasks"}.',
        )

    options: Dict[str, Any] = {}
    unknown: List[str] = []
    for key, value in raw.items():
        canonical = _MCS_OPTION_ALIASES.get(str(key), str(key))
        if canonical not in _VALID_MCS_OPTIONS:
            unknown.append(str(key))
            continue
        options[canonical] = value
    if unknown:
        raise InspectionError(
            "MCS_OPTIONS_INVALID",
            f"Unknown mcsOptions key(s): {', '.join(sorted(unknown))}.",
            hint="Use method, methods or contains.",
        )

    methods: List[str] = []

    def add_method(value: Any) -> None:
        if not (isinstance(value, str) and value.strip()):
            raise InspectionError(
                "MCS_OPTIONS_INVALID",
                "MCS method names must be non-empty strings.",
                hint='Example: {"method": "list_tasks"} or {"methods": ["list_tasks"]}.',
            )
        name = value.strip()
        if name not in methods:
            methods.append(name)

    if "method" in options:
        add_method(options["method"])
    if "methods" in options:
        raw_methods = options["methods"]
        if isinstance(raw_methods, str):
            raw_methods = [raw_methods]
        if not (isinstance(raw_methods, (list, tuple)) and raw_methods):
            raise InspectionError(
                "MCS_OPTIONS_INVALID",
                "mcsOptions.methods must be a non-empty array of method names.",
                hint='Example: {"methods": ["list_tasks", "save_task"]}.',
            )
        for item in raw_methods:
            add_method(item)

    contains = options.get("contains")
    if contains is not None:
        if not (isinstance(contains, str) and contains.strip()):
            raise InspectionError(
                "MCS_OPTIONS_INVALID",
                "mcsOptions.contains must be a non-empty string.",
                hint='Example: {"contains": "task"} matches names containing "task".',
            )
        contains = contains.strip()

    normalized: Dict[str, Any] = {}
    if methods:
        normalized["methods"] = methods
    if contains:
        normalized["contains"] = contains
    if not normalized:
        raise InspectionError(
            "MCS_OPTIONS_INVALID",
            "mcsOptions needs method, methods or contains.",
            hint='Example: {"method": "list_tasks"}.',
        )
    return normalized


def select_mcs_method_names(
    available: Iterable[str],
    options: Dict[str, Any],
) -> Tuple[List[str], List[str]]:
    """Resolve the requested method names against the available ones."""

    names = [str(name) for name in available if str(name)]
    selected = list(names)
    missing: List[str] = []

    wanted = options.get("methods")
    if wanted:
        wanted_set = {str(name) for name in wanted}
        available_set = set(names)
        missing = [name for name in wanted if str(name) not in available_set]
        selected = [name for name in selected if name in wanted_set]

    contains = options.get("contains")
    if contains:
        needle = str(contains).casefold()
        selected = [name for name in selected if needle in name.casefold()]

    return selected, missing


def split_mcs_methods(source: str) -> Dict[str, str]:
    """Split one MCS source into ``{method_name: block_text}``."""

    lines = str(source or "").splitlines()
    blocks: Dict[str, str] = {}
    current_name = ""
    current_start = 0
    for index, line in enumerate(lines):
        match = _MCS_BOUNDARY.match(line)
        if match is None:
            continue
        if current_name:
            blocks[current_name] = "\n".join(lines[current_start:index]).rstrip("\n")
        kind, name = match.groups()
        if kind == "def":
            current_name = name
            current_start = index
        else:
            current_name = ""
            current_start = index
    if current_name:
        blocks[current_name] = "\n".join(lines[current_start:]).rstrip("\n")
    return blocks


def filter_mcs_source(source: str, methods: Iterable[str]) -> Tuple[str, List[str]]:
    """Return only the requested method blocks plus the names that were absent."""

    blocks = split_mcs_methods(source)
    selected: List[str] = []
    missing: List[str] = []
    for name in methods:
        block = blocks.get(str(name))
        if block is None:
            missing.append(str(name))
            continue
        selected.append(block)
    return "\n\n".join(selected), missing


def mcs_method_filter_error(
    available: Iterable[str],
    missing: Iterable[str],
    options: Dict[str, Any],
    hint: str = "",
) -> Dict[str, Any]:
    """Stable ``MCS_METHOD_NOT_FOUND`` payload listing what is available."""

    names = sorted({str(name) for name in available if str(name)})
    missing_names = [str(name) for name in missing]
    if missing_names:
        message = f"MCS method(s) not found: {', '.join(missing_names)}"
    elif options.get("methods") and options.get("contains"):
        message = (
            f"The intersection of contains={options.get('contains')!r} and methods="
            f"{options.get('methods')!r} is empty."
        )
    elif options.get("contains"):
        message = f"No MCS method matches contains={options.get('contains')!r}."
    elif options.get("methods"):
        message = f"No MCS method matches methods={options.get('methods')!r}."
    else:
        message = "No MCS method matches mcsOptions."
    payload: Dict[str, Any] = {
        "status": "error",
        "code": "MCS_METHOD_NOT_FOUND",
        "error": message,
        "available": names[:50],
        "hint": hint,
    }
    if missing_names:
        payload["missing"] = missing_names
    return payload
