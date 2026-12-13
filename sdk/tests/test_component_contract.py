"""Component contract: single source, generated artifacts, P0 descriptors."""

from __future__ import annotations

import json
from pathlib import Path

from mcl_sdk.domain.parser.component_export import render_contract_json, render_contract_ts
from mcl_sdk.domain.parser.registry import COMPONENT_ALIASES, COMPONENT_CONTRACT_VERSION, ComponentRegistry

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_registry_table_matches_generated_json():
    generated = REPO_ROOT / "contracts" / "components.json"
    assert generated.is_file(), generated
    assert generated.read_text(encoding="utf-8") == render_contract_json()
    payload = json.loads(generated.read_text(encoding="utf-8"))
    assert payload["version"] == COMPONENT_CONTRACT_VERSION
    assert payload["aliases"] == COMPONENT_ALIASES


def test_registry_table_matches_generated_ts():
    generated = REPO_ROOT / "browser" / "src" / "render" / "componentContract.generated.ts"
    assert generated.is_file(), generated
    assert generated.read_text(encoding="utf-8") == render_contract_ts()


def test_p0_descriptors_are_complete():
    required = ["table", "tab_view", "dialog", "notice", "form_field"]
    for name in required:
        descriptor = ComponentRegistry.get_descriptor(name)
        assert descriptor is not None, name
        assert descriptor["status"] == "implemented", name
        assert descriptor["render_role"], name
        assert descriptor["a11y_role"], name
        assert descriptor["props"], name
        assert descriptor["renderer_support"]["dom"] == "full", name
        assert "canvas" in descriptor["renderer_support"], name
        assert descriptor["theme_tokens"], name
        assert descriptor["layout_props"] == ["layout"]
    # data_grid is the alias for the table/data-grid primitive.
    assert COMPONENT_ALIASES["data_grid"] == "table"
    assert ComponentRegistry.get_descriptor("data_grid")["name"] == "table"
    assert ComponentRegistry.resolve_render_role("data_grid") == "table"


def test_every_implemented_descriptor_is_renderer_agnostic():
    table = ComponentRegistry.contract_table()
    for name, descriptor in table["components"].items():
        if descriptor["status"] == "planned":
            continue
        assert descriptor["render_role"], name
        assert descriptor["a11y_role"], name
        assert "dom" in descriptor["renderer_support"], name
        assert "canvas" in descriptor["renderer_support"], name
        assert "native" in descriptor["renderer_support"], name
        assert descriptor["layout_props"] == ["layout"], name
        assert isinstance(descriptor["props"], dict), name


def test_planned_descriptors_are_not_builtin():
    for name in ("tree", "virtual_list", "date_picker"):
        descriptor = ComponentRegistry.get_descriptor(name)
        assert descriptor is not None
        assert descriptor["status"] == "planned"
        assert ComponentRegistry.is_built_in(name) is False
        assert ComponentRegistry.get_metadata(name)["target_tag"] == "div"


def test_legacy_metadata_shape_is_preserved():
    input_meta = ComponentRegistry.get_metadata("input")
    assert input_meta["target_tag"] == "input"
    assert "input" in input_meta["supported_events"]
    assert "mcl-input" in input_meta["default_css_classes"]
    assert "value" in input_meta["optional"]

    textarea_meta = ComponentRegistry.get_metadata("textarea")
    assert textarea_meta["target_tag"] == "textarea"
    assert "mcl-textarea" in textarea_meta["default_css_classes"]

    assert ComponentRegistry.is_built_in("button") is True
    assert ComponentRegistry.is_built_in("tree") is False
    assert ComponentRegistry.is_built_in("__universal__") is False


def test_text_input_is_deprecated_with_replacement():
    descriptor = ComponentRegistry.get_descriptor("text_input")
    assert descriptor["status"] == "deprecated"
    assert descriptor["deprecated"] is True
    assert descriptor["replacement"] == "input"
    assert ComponentRegistry.is_built_in("text_input") is True


def test_input_context_defaults_are_declared():
    assert ComponentRegistry.input_context_default("input") == ""
    assert ComponentRegistry.input_context_default("textarea") == ""
    assert ComponentRegistry.input_context_default("checkbox") == []
    assert ComponentRegistry.input_context_default("table") == []
    assert ComponentRegistry.input_context_default("pagination") == 1
    assert ComponentRegistry.input_context_default("dialog") is None
