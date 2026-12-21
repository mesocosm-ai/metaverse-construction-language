"""Snapshot source retention and section-aware source diffing.

A snapshot keeps the derived artifacts, not the page files, so "what changed
between these two compiles" needs its own small retention layer.  The runtime
records the page sources it compiled; ``mcl_inspect_space`` reads them back.
"""

from __future__ import annotations

import difflib
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from threading import RLock
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from .source_document import SourceDocument

DEFAULT_SNAPSHOTS_PER_SPACE = 20
MAX_CHANGE_LINES = 200

SECTION_ORDER = ("preamble", "view", "style", "script", "other")
NAMED_SECTIONS = ("view", "style", "script")


@dataclass
class SnapshotSourceRecord:
    """The page sources recorded for one compile of one Space."""

    snapshot_id: str
    space_id: str
    files: Dict[str, str] = field(default_factory=dict)
    captured_at: str = ""


class SnapshotSourceStore:
    """Bounded, in-process ``snapshot_id -> {path: source}`` retention.

    Every Space keeps at most ``max_per_space`` snapshots; the oldest one is
    dropped when the budget is exceeded.  Keeping the newest snapshot per Space
    is what lets ``mcl_inspect_space`` diff "what changed since the last
    compile" without re-reading the workspace.
    """

    def __init__(self, max_per_space: int = DEFAULT_SNAPSHOTS_PER_SPACE) -> None:
        self._lock = RLock()
        self._max_per_space = max(1, int(max_per_space))
        # space_id -> OrderedDict[snapshot_id -> SnapshotSourceRecord]
        self._records: Dict[str, "OrderedDict[str, SnapshotSourceRecord]"] = {}

    def record(
        self,
        space_id: str,
        snapshot_id: str,
        files: Dict[str, str],
        captured_at: Optional[str] = None,
    ) -> None:
        if not space_id or not snapshot_id:
            return
        captured = captured_at or datetime.now(timezone.utc).isoformat(timespec="seconds")
        with self._lock:
            bucket = self._records.setdefault(space_id, OrderedDict())
            bucket[snapshot_id] = SnapshotSourceRecord(
                snapshot_id=snapshot_id,
                space_id=space_id,
                files=dict(files or {}),
                captured_at=captured,
            )
            while len(bucket) > self._max_per_space:
                bucket.popitem(last=False)

    def files(self, space_id: str, snapshot_id: str) -> Optional[Dict[str, str]]:
        with self._lock:
            record = self._records.get(space_id, {}).get(snapshot_id)
            return dict(record.files) if record else None

    def snapshot_ids(self, space_id: str) -> List[str]:
        with self._lock:
            return list(self._records.get(space_id, {}).keys())


def split_source_sections(source: str) -> Dict[str, List[str]]:
    """Split one page source into ``preamble/view/style/script/other`` lines.

    Lines are returned 0-based per section so the caller never has to translate
    document line numbers again.  A document without any top-level section keeps
    everything under ``preamble``.
    """

    document = SourceDocument(source)
    sections: Dict[str, List[str]] = {}
    lines = document.lines
    spans = document.sections
    if not spans:
        return {
            "preamble": list(lines),
            "view": [],
            "style": [],
            "script": [],
            "other": [],
        }
    sections["preamble"] = list(lines[: max(0, spans[0].open_line - 1)])
    for span in spans:
        bucket = sections.setdefault(span.name, [])
        bucket.extend(
            lines[span.start_line - 1: span.end_line] if span.line_count > 0 else []
        )
    last = spans[-1]
    sections["other"] = list(lines[last.close_line: None])
    for name in NAMED_SECTIONS:
        sections.setdefault(name, [])
    return sections


def _section_stats(old_lines: Sequence[str], new_lines: Sequence[str]) -> Dict[str, int]:
    """Count added/removed/modified lines between two section bodies."""

    matcher = difflib.SequenceMatcher(None, list(old_lines), list(new_lines), autojunk=False)
    added = removed = modified = 0
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "insert":
            added += j2 - j1
        elif tag == "delete":
            removed += i2 - i1
        elif tag == "replace":
            modified += max(i2 - i1, j2 - j1)
    return {"added": added, "removed": removed, "modified": modified}


def diff_sources(
    from_source: str,
    to_source: str,
    path: str = "main.mcl",
) -> Dict[str, Any]:
    """Section-aware diff between two page sources.

    The payload answers "what changed" for ``mcl_inspect_space``: a per-section
    counter, one entry per changed region with the changed lines (``-`` removed,
    ``+`` added) capped at ``MAX_CHANGE_LINES``.
    """

    old_sections = split_source_sections(from_source)
    new_sections = split_source_sections(to_source)
    order: List[str] = []
    for name in tuple(old_sections.keys()) + tuple(new_sections.keys()):
        if name not in order:
            order.append(name)

    stats_sections: List[Dict[str, Any]] = []
    changes: List[Dict[str, Any]] = []
    for name in order:
        old_lines = old_sections.get(name, [])
        new_lines = new_sections.get(name, [])
        stats = _section_stats(old_lines, new_lines)
        stats_sections.append({"name": name, "stats": stats})
        if not any(stats.values()):
            continue
        matcher = difflib.SequenceMatcher(None, old_lines, new_lines, autojunk=False)
        for tag, i1, i2, j1, j2 in matcher.get_opcodes():
            if tag == "equal":
                continue
            lines: List[Dict[str, Any]] = []
            for offset, text in enumerate(old_lines[i1:i2]):
                lines.append({"op": "-", "line": i1 + offset + 1, "text": text})
            for offset, text in enumerate(new_lines[j1:j2]):
                lines.append({"op": "+", "line": j1 + offset + 1, "text": text})
            lines_truncated = False
            if len(lines) > MAX_CHANGE_LINES:
                lines = lines[:MAX_CHANGE_LINES]
                lines_truncated = True
            change: Dict[str, Any] = {
                "section": name,
                "op": tag,
                "fromLines": [i1 + 1, i2] if i2 > i1 else [],
                "toLines": [j1 + 1, j2] if j2 > j1 else [],
                "lines": lines,
            }
            if lines_truncated:
                change["linesTruncated"] = True
            changes.append(change)

    summary = {
        "added": sum(item["stats"]["added"] for item in stats_sections),
        "removed": sum(item["stats"]["removed"] for item in stats_sections),
        "modified": sum(item["stats"]["modified"] for item in stats_sections),
        "files": 1,
    }
    return {
        "files": [
            {
                "path": path,
                "sections": stats_sections,
                "changes": changes,
            }
        ],
        "summary": summary,
    }
