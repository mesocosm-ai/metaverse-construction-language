"""Dead style selector diagnostics (``MCL-STYLE-002``) and the
``[class: name]`` pseudo-component trap (``MCL-COMP-008``).

Both codes exist because the compiler used to accept these authoring mistakes
silently: the page compiled with zero diagnostics while every class rule was
dead, and the only symptom was an unstyled (or non-overlay) page at runtime.
"""

from __future__ import annotations

from mcl_sdk.application.compiler.orchestrator import CompileOrchestrator, CompileRequest
from mcl_sdk.domain.contract.schema import LanguageType


def _compile(view: str, style: str = "") -> object:
    source = f"<view>\n{view}\n</view>\n<style>\n{style}\n</style>\n<script>\nstate:\n    a: 1\n</script>"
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


def _codes(snapshot) -> list[str]:
    return [str(item.code) for item in snapshot.diagnostics]


def _messages(snapshot, code: str) -> list[str]:
    return [str(item.message) for item in snapshot.diagnostics if str(item.code) == code]


def test_class_pseudo_component_name_is_reported():
    snapshot = _compile('[class: overlay]\n    [text: "hi"]')
    assert "MCL-COMP-008" in _codes(snapshot)
    message = _messages(snapshot, "MCL-COMP-008")[0]
    assert "class: overlay" in message
    assert '{"class": "overlay"}' in message


def test_class_pseudo_component_name_is_reported_once_per_page():
    snapshot = _compile(
        '[class: a]\n    [text: "1"]\n[class: b]\n    [text: "2"]\n[class: c]\n    [text: "3"]'
    )
    assert _codes(snapshot).count("MCL-COMP-008") == 1
    assert "3 个节点" in _messages(snapshot, "MCL-COMP-008")[0]


def test_dead_class_rule_is_reported():
    snapshot = _compile('[div]\n    {"class": "used"}', '{"class":"never_used"}\n    color: red')
    assert "MCL-STYLE-002" in _codes(snapshot)
    assert "never_used" in _messages(snapshot, "MCL-STYLE-002")[0]


def test_dead_id_rule_is_reported():
    snapshot = _compile('[div]\n    {"id": "used"}', '{"id":"never_used"}\n    color: red')
    assert "MCL-STYLE-002" in _codes(snapshot)


def test_matching_class_rule_is_clean():
    snapshot = _compile('[div]\n    {"class": "card"}', '{"class":"card"}\n    color: red')
    assert "MCL-STYLE-002" not in _codes(snapshot)


def test_class_rule_matching_pseudo_component_gets_targeted_hint():
    snapshot = _compile('[class: overlay]\n    [text: "hi"]', '{"class":"overlay"}\n    color: red')
    messages = _messages(snapshot, "MCL-STYLE-002")
    assert any("视图里用的是" in message for message in messages)


def test_pseudo_component_selector_is_reported():
    snapshot = _compile('[div]\n    {"class": "card"}', '[class: card]\n    color: red')
    messages = _messages(snapshot, "MCL-STYLE-002")
    assert any("不是 class 选择器" in message for message in messages)


def test_hover_inside_class_value_is_not_dead():
    snapshot = _compile(
        '[button]\n    {"class": "btn"}',
        '{"class":"btn:hover"}\n    background: red',
    )
    assert "MCL-STYLE-002" not in _codes(snapshot)


def test_compound_class_selector_matches_same_node():
    snapshot = _compile(
        '[div]\n    {"class": "kpi ok"}',
        '{"class":"kpi.ok"}\n    color: green',
    )
    assert "MCL-STYLE-002" not in _codes(snapshot)


def test_dynamic_class_binding_suppresses_dead_class_rule():
    snapshot = _compile(
        '[div]\n    {"class": "$row.chip"}',
        '{"class":"chip-warn"}\n    color: orange',
    )
    assert "MCL-STYLE-002" not in _codes(snapshot)


def test_component_selector_without_target_is_not_reported():
    # Styling a built-in that this page does not use is harmless and common in
    # shared style blocks; only identity selectors and the pseudo-name trap warn.
    snapshot = _compile('[div]\n    {"class": "card"}', '[table]\n    color: red')
    assert "MCL-STYLE-002" not in _codes(snapshot)


def test_component_library_classes_are_never_dead():
    """``[tab_view]`` renders ``.mcl-tab*`` itself; a page override is live.

    The static view index only sees classes written in the page source, so the
    renderer-owned ``mcl-`` namespace must never be called dead — that false
    positive surfaced as a blocking "Space is partially available" banner.
    """
    snapshot = _compile(
        '[tab_view]\n    {"tabs": [{"key": "a", "label": "A"}], "active": "a"}',
        '{"class":"mcl-tab-list"}\n    display: flex\n'
        '{"class":"mcl-tab"}\n    color: #333\n'
        '{"class":"mcl-tab"}:hover\n    color: #000\n'
        '{"class":"mcl-tab-active"}\n    background: #fff',
    )
    assert "MCL-STYLE-002" not in _codes(snapshot)
    # The rules still ship — only the "dead" claim is dropped.
    css = snapshot.render_artifacts.style.css_text
    assert ".mcl-tab-list" in css
    assert ".mcl-tab-active" in css


def test_dead_rule_is_information_not_a_warning():
    """A leftover rule is authoring advice; it never blocks rendering."""
    snapshot = _compile('[div]\n    {"class": "used"}', '{"class":"never_used"}\n    color: red')

    item = next(item for item in snapshot.diagnostics if str(item.code) == "MCL-STYLE-002")
    severity = item.severity.value if hasattr(item.severity, "value") else str(item.severity)
    assert severity == "Information"
    assert "页面渲染不受影响" in str(item.message)
