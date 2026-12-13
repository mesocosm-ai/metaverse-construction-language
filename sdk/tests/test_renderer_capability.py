"""Renderer capability matrix (T3): generated artifacts and narrow-prototype policy."""

from __future__ import annotations

import json
from pathlib import Path

from mcl_sdk.domain.parser.capability_export import (
    CANVAS_NATIVE,
    STRUCTURAL_PRIMITIVES,
    capability_table,
    render_capability_json,
    render_capability_ts,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
CAPABILITY_JSON = REPO_ROOT / "contracts" / "renderer-capability.json"
CAPABILITY_TS = REPO_ROOT / "browser" / "src" / "render" / "adapter" / "capabilityMatrix.generated.ts"
LEVELS = {"full", "partial", "fallback", "planned", "none"}
STRATEGIES = {"native", "native-partial", "hybrid-dom", "placeholder"}


def test_generated_capability_artifacts_are_fresh():
    assert CAPABILITY_JSON.is_file(), CAPABILITY_JSON
    assert CAPABILITY_TS.is_file(), CAPABILITY_TS
    assert CAPABILITY_JSON.read_text(encoding="utf-8") == render_capability_json()
    assert CAPABILITY_TS.read_text(encoding="utf-8") == render_capability_ts()


def test_every_component_has_a_matrix_row():
    payload = json.loads(CAPABILITY_JSON.read_text(encoding="utf-8"))
    components = json.loads((REPO_ROOT / "contracts" / "components.json").read_text(encoding="utf-8"))["components"]
    assert set(components) == set(payload["components"])
    for name, row in payload["components"].items():
        assert row["kind"] == "component", name
        assert row["dom"] in LEVELS, name
        assert row["canvas"] in LEVELS, name
        assert row["native"] in LEVELS, name
        assert row["canvas_strategy"] in STRATEGIES, name
        assert row["native_strategy"] in STRATEGIES, name
        # No component may claim a native canvas strategy unless the T3 narrow
        # prototype implements it; otherwise the matrix would lie to hosts.
        if row["canvas_strategy"] in {"native", "native-partial"}:
            assert name in CANVAS_NATIVE, name


def test_narrow_prototype_set_is_native():
    payload = json.loads(CAPABILITY_JSON.read_text(encoding="utf-8"))
    for name in CANVAS_NATIVE:
        row = payload["components"][name]
        assert row["canvas_strategy"] == "native", name
        assert row["canvas"] == "full", name
        assert row["native_strategy"] == "native", name
    # Planned/unimplemented components keep a concrete DOM fallback.
    assert payload["components"]["table"]["canvas_strategy"] == "hybrid-dom"
    assert payload["components"]["markdown"]["canvas_strategy"] == "hybrid-dom"
    assert payload["components"]["markdown"]["canvas_fallback"] == "hybrid-dom"


def test_structural_primitives_cover_the_kanban_chain():
    payload = json.loads(CAPABILITY_JSON.read_text(encoding="utf-8"))
    names = {row["name"] for row in payload["primitives"]}
    assert names == set(STRUCTURAL_PRIMITIVES)
    for row in payload["primitives"]:
        assert row["kind"] == "structural"
        assert row["canvas_strategy"] == "native"
        assert row["native_strategy"] == "native"
        assert row["dom"] == "full"


def test_capability_table_declares_renderer_fallbacks():
    payload = capability_table()
    assert payload["renderers"]["canvas"]["fallback"] == "hybrid-dom"
    assert payload["renderers"]["native"]["fallback"] == "placeholder"
    # The TS artifact embeds the same rows as the JSON artifact.
    ts = CAPABILITY_TS.read_text(encoding="utf-8")
    assert "RENDERER_CAPABILITY_MATRIX" in ts
    assert '"canvas_strategy": "hybrid-dom"' in ts
    assert '"canvas_strategy": "native"' in ts
