"""Kanban end-to-end PoC on the Space supplied through MCL_POC_SPACE.

The run is skipped when the live Space is not present.  It copies the same
business sources twice, drops ``data.json`` so both copies start from the same
deterministic seed, and drives the chain in ``strict`` and ``legacy`` mode.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

import kanban_harness  # noqa: E402  (conftest adds sdk/bench to sys.path)

SOURCE_SPACE = kanban_harness.DEFAULT_SOURCE_SPACE

pytestmark = pytest.mark.skipif(
    not (SOURCE_SPACE / "main.mcs").is_file(),
    reason=f"PoC source Space not found: {SOURCE_SPACE}",
)


def test_kanban_chain_end_to_end(tmp_path: Path):
    root = tmp_path / "strict"
    root.mkdir()
    result = kanban_harness.run_mode(SOURCE_SPACE, root, runtime="strict")
    assert result["runtime"]["mode"] == "strict"
    assert result["runtime"]["contract_version"] == "2.2.0"
    task = result["task"]
    assert task["from"] != task["to"]
    assert result["after_reload"] == task["to"]
    for name in ("init", "open_task_detail", "advance_task", "reload_init"):
        step = result["steps"][name]
        assert step["isSuccess"] is True, name
        assert step["invocation"]["execution_mode"] == "structured", (name, step["invocation"])
    assert result["conflict"] == {"ok": False, "conflict": True}
    # v2 responses carry a patch, not the full page state.
    assert "columns" in result["steps"]["init"]["statePatch"]
    assert "task_detail" in result["steps"]["open_task_detail"]["statePatch"]


def test_kanban_chain_legacy_matches_strict(tmp_path: Path):
    strict_root = tmp_path / "strict"
    legacy_root = tmp_path / "legacy"
    strict_root.mkdir()
    legacy_root.mkdir()
    strict = kanban_harness.run_mode(SOURCE_SPACE, strict_root, runtime="strict")
    legacy = kanban_harness.run_mode(SOURCE_SPACE, legacy_root, runtime="legacy")
    assert legacy["runtime"]["mode"] == "legacy"
    assert legacy["runtime"]["contract_version"] == "2.0.0"

    # Same inputs, same observable outcome.
    assert strict["task"] == legacy["task"]
    assert strict["after_reload"] == legacy["after_reload"] == strict["task"]["to"]
    for name in ("init", "open_task_detail", "advance_task", "reload_init"):
        assert strict["steps"][name]["methodReturnData"] == legacy["steps"][name]["methodReturnData"], name

    def columns(run):
        return kanban_harness.normalize(
            [
                {"key": column.get("key"), "ids": [item.get("id") for item in column.get("tasks") or []]}
                for column in (run["final_state"].get("columns") or [])
            ]
        )

    assert columns(strict) == columns(legacy)
