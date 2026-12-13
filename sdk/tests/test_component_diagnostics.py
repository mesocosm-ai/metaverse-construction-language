"""Compile-time component contract diagnostics (``MCL-COMP-*``)."""

from __future__ import annotations

from pathlib import Path

import pytest

from mcl_sdk.application.compiler.orchestrator import CompileOrchestrator, CompileRequest
from mcl_sdk.domain.contract.schema import LanguageType
from mcl_sdk.server.runtime import ReferenceRuntime
from mcl_sdk.server.spaces import ReferenceSpaces


def _compile(source: str):
    return CompileOrchestrator().compile(
        CompileRequest(
            source_code=source,
            language_type=LanguageType.MCL,
            contract_version="2.2.0",
            profile_name="strict",
            target="default",
            runtime_mode="compat",
        )
    )


def _codes(snapshot) -> set[str]:
    return {str(item.code) for item in snapshot.diagnostics}


def _item_code(item) -> str:
    if isinstance(item, dict):
        return str(item.get("code") or "")
    return str(getattr(item, "code", "") or "")


def _source(body: str) -> str:
    return "<view>\n" + body + "\n</view>"


def test_unknown_prop_is_a_warning():
    snapshot = _compile(_source('[table]\n  {"columns": [], "rows": [], "bogus": 1}'))
    assert "MCL-COMP-001" in _codes(snapshot)


def test_unknown_event_is_a_warning():
    snapshot = _compile(_source('[button]\n  {"text": "x", "onChange": "noop"}'))
    assert "MCL-COMP-002" in _codes(snapshot)


def test_required_prop_is_reported():
    snapshot = _compile(_source('[table]\n  {"rows": []}'))
    assert "MCL-COMP-003" in _codes(snapshot)


def test_static_type_and_enum_are_checked():
    snapshot = _compile(_source('[table]\n  {"columns": "nope", "rows": []}'))
    assert "MCL-COMP-004" in _codes(snapshot)

    snapshot = _compile(_source('[notice]\n  {"kind": "nope", "text": "x"}'))
    assert "MCL-COMP-004" in _codes(snapshot)


def test_binding_values_skip_static_type_checks():
    snapshot = _compile(
        _source('[table]\n  {"columns": "$self.columns", "rows": "$self.rows", "selectable": "$self.loading"}')
    )
    assert "MCL-COMP-004" not in _codes(snapshot)


def test_svg_is_display_only_and_does_not_require_id():
    # SVG content comes from styles; an id is optional (universal attribute).
    snapshot = _compile(_source('[svg]\n  {"class": "icon"}'))
    assert "MCL-COMP-003" not in _codes(snapshot)

    bare = _compile(_source("[svg]"))
    assert "MCL-COMP-003" not in _codes(bare)


def test_svg_supports_click_events():
    snapshot = _compile(_source('[svg]\n  {"class": "icon", "onClick": "open_detail"}'))
    assert "MCL-COMP-002" not in _codes(snapshot)


def test_deprecated_text_input_has_a_component_diagnostic():
    snapshot = _compile(_source('[text_input]\n  {"id": "legacy"}'))
    codes = _codes(snapshot)
    assert "MCL-COMP-005" in codes
    assert "MCL-INPUT-DEPRECATED-001" not in codes


def test_planned_component_is_warned_but_renders_as_universal():
    snapshot = _compile(_source('[tree]\n  {"nodes": []}'))
    assert "MCL-COMP-007" in _codes(snapshot)
    # Planned names must not be marked as built-in in the render IR.
    assert snapshot.render_artifacts is not None
    view_ir = snapshot.render_artifacts.view_ir_root
    assert view_ir is not None
    tree = next((node for node in view_ir.children if node.component_name == "tree"), None)
    assert tree is not None
    assert tree.target_html_tag == "div"
    assert "mcl-universal" in tree.default_css_classes


def test_valid_p0_components_compile_without_component_diagnostics():
    cases = {
        "table": '{"columns": ["a"], "rows": [], "selectable": true, "sort_by": "a", "sort_order": "asc"}',
        "tab_view": '{"tabs": [{"key": "a", "label": "A"}], "active": "a"}',
        "dialog": '{"open": true, "title": "T", "close_text": "关闭"}',
        "notice": '{"kind": "warning", "title": "T", "text": "x", "dismissible": true}',
        "form_field": '{"label": "L", "hint": "H", "required": true, "for": "name"}',
    }
    for name, attrs in cases.items():
        snapshot = _compile(_source(f"[{name}]\n  {attrs}"))
        assert not {code for code in _codes(snapshot) if code.startswith("MCL-COMP")}, (name, _codes(snapshot))


def test_each_p0_component_reports_an_unknown_prop():
    cases = {
        "table": '{"columns": [], "rows": [], "bogus": 1}',
        "tab_view": '{"tabs": [], "bogus": 1}',
        "dialog": '{"open": false, "bogus": 1}',
        "notice": '{"text": "x", "bogus": 1}',
        "form_field": '{"label": "L", "bogus": 1}',
    }
    for name, attrs in cases.items():
        snapshot = _compile(_source(f"[{name}]\n  {attrs}"))
        assert "MCL-COMP-001" in _codes(snapshot), name


@pytest.mark.skipif(not (Path.home() / "mcl-spaces").is_dir(), reason="local Spaces not available")
def test_existing_spaces_have_no_new_component_diagnostics():
    spaces_root = Path.home() / "mcl-spaces"
    spaces = ReferenceSpaces(str(spaces_root))
    failures = {}
    for space_id in ("sample-chat", "calculator", "sample-board", "sample-docs", "sample-research", "sample-lab"):
        runtime = ReferenceRuntime()
        space = spaces.get(space_id)
        if space is None:
            continue
        started = runtime.compile(space)
        codes = {_item_code(item) for item in started.get("diagnostics") or []}
        component_codes = {code for code in codes if code.startswith("MCL-COMP")}
        if component_codes:
            failures[space_id] = sorted(component_codes)
        pages = list((space.page_index.pages if space.page_index else {}).keys())
        for route in pages:
            if route == "/":
                continue
            artifact = runtime.page_artifact(space, route, reset_state=False)
            page_codes = {
                _item_code(item)
                for item in artifact.get("diagnostics") or []
                if _item_code(item).startswith("MCL-COMP")
            }
            if page_codes:
                failures[f"{space_id}:{route}"] = sorted(page_codes)
    assert not failures, failures
