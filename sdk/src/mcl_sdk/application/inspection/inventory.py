"""Element, binding and state inventory for one MCL page.

Parsing reuses the production lexer/parser, so the inventory describes exactly
the tree the compiler sees.  Nothing here writes to the workspace or to a
runtime.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from mcl_sdk.domain.contract.schema import ASTNode, LanguageType
from mcl_sdk.domain.parser.lexer import SourceCursor, Lexer
from mcl_sdk.domain.parser.parser import Parser
from mcl_sdk.domain.parser.recovery import NodeRecoveryEngine
from mcl_sdk.domain.parser.script_parser import ScriptBlockParser

from .source_document import SourceDocument
from .style_analysis import StyleRule, class_names, collect_style_rules

AUTO_ID_PREFIX = "mcl-"
_AUTO_ID_RE = re.compile(r"^auto_id_")
_STATE_REF_RE = re.compile(r"(?:\$)?self\.([A-Za-z_]\w*)")


def parse_page_ast(source: str) -> ASTNode:
    """Parse one page source into the compiler's AST."""

    tokens = Lexer(SourceCursor(source or ""), language_type="MCL").tokenize()
    ast, _diagnostics = Parser(LanguageType.MCL).parse(tokens)
    return NodeRecoveryEngine([]).recover(ast)


def _section_node(ast: ASTNode, node_type: str) -> Optional[ASTNode]:
    for child in ast.children:
        if child.node_type == node_type:
            return child
    return None


def _event_bindings(node: ASTNode) -> Dict[str, str]:
    """Event bindings of one node (nested in ``properties["events"]``)."""

    properties = node.properties or {}
    raw = properties.get("events") or properties.get("eventBindings") or {}
    bindings: Dict[str, str] = {}
    if isinstance(raw, dict):
        for key, value in raw.items():
            if isinstance(value, str) and value.strip():
                bindings[str(key)] = value.strip()
    return bindings


def _line_of(node: ASTNode) -> int:
    if node.source_range is None:
        return 0
    return int(node.source_range.start_line)


def _explicit_id(node: ASTNode) -> str:
    node_id = str(node.properties.get("id") or "")
    if _AUTO_ID_RE.match(node_id):
        return ""
    return node_id


def _class_value(node: ASTNode) -> str:
    raw = node.properties.get("class")
    if isinstance(raw, (list, tuple)):
        return " ".join(str(item) for item in raw)
    return str(raw or "")


def _walk_view(node: ASTNode, depth: int = 0) -> Iterable[Tuple[ASTNode, int]]:
    for child in node.children:
        yield child, depth
        yield from _walk_view(child, depth + 1)


def _control_kind(node: ASTNode) -> str:
    """Name one structural control node after its expression kind."""

    expression = str((node.properties or {}).get("expression") or "").strip()
    if expression.startswith("{when:"):
        return "when"
    if expression.startswith("{each:"):
        return "each"
    return ""


def _node_component(node: ASTNode) -> str:
    name = str(
        (node.properties or {}).get("componentName")
        or (node.properties or {}).get("component_name")
        or ""
    )
    if name:
        return name
    return _control_kind(node)


def outline_view_nodes(ast: ASTNode) -> Tuple[List[Dict[str, Any]], int]:
    """Depth/line outline of the view nodes, plus the total node count."""

    root = _section_node(ast, "view") or ast
    nodes: List[Dict[str, Any]] = []
    total = 0
    for node, depth in _walk_view(root):
        total += 1
        nodes.append(
            {
                "line": _line_of(node),
                "depth": depth,
                "component": _node_component(node),
                "id": _explicit_id(node),
                "class": _class_value(node),
            }
        )
    return nodes, total


def iter_view_nodes(ast: ASTNode) -> Iterable[Dict[str, Any]]:
    """Flatten every view node into ``{line, id, classes, component}``."""

    root = _section_node(ast, "view") or ast
    for node, depth in _walk_view(root):
        class_value = _class_value(node)
        yield {
            "line": _line_of(node),
            "depth": depth,
            "id": _explicit_id(node),
            "classes": [part for part in class_value.split() if part],
            "class": class_value,
            "component": _node_component(node),
        }


def _static_classes(value: str) -> List[str]:
    if "$" in value:
        return []
    return [part for part in value.split() if part]


def _script_state(script: Optional[ASTNode], document: SourceDocument) -> List[Dict[str, Any]]:
    if not script:
        return []
    code = script.properties.get("code", "")
    try:
        parsed = ScriptBlockParser().parse(code)
    except Exception:  # noqa: BLE001 - a broken script yields no state inventory
        return []
    state = dict(getattr(parsed, "state", {}) or {})
    lines = {name: 0 for name in state}
    for number, text in enumerate(document.lines, start=1):
        stripped = text.strip()
        for name in state:
            if not lines[name] and stripped.startswith(f"{name}("):
                lines[name] = number
    return [
        {"name": name, "default": state[name], "line": lines.get(name, 0)}
        for name in state
    ]


def build_inventory(
    document: SourceDocument,
    rules: Optional[Sequence[StyleRule]] = None,
) -> Dict[str, Any]:
    """Component / class / id / handler / state inventory of one page."""

    from .style_analysis import analyze_style

    ast = parse_page_ast(document.text)
    view_root = _section_node(ast, "view") or ast
    script_root = _section_node(ast, "script")

    components: Dict[str, int] = {}
    ids: List[str] = []
    handlers: Dict[str, List[str]] = {}
    handler_counts: Dict[str, int] = {}
    used_classes: List[str] = []
    dynamic_bindings: List[str] = []

    for node_obj, _depth in _walk_view(view_root):
        properties = node_obj.properties or {}
        name = _node_component(node_obj)
        if name:
            components[name] = components.get(name, 0) + 1
        node_id = _explicit_id(node_obj)
        if node_id and node_id not in ids:
            ids.append(node_id)
        class_value = _class_value(node_obj)
        for item in class_value.split():
            if not item:
                continue
            if item not in used_classes:
                used_classes.append(item)
            if "$" in item and item not in dynamic_bindings:
                dynamic_bindings.append(item)
        for event_name, method in _event_bindings(node_obj).items():
            target = node_id or f"line:{_line_of(node_obj)}"
            bucket = handlers.setdefault(event_name, [])
            if target not in bucket:
                bucket.append(target)
            handler_counts[event_name] = handler_counts.get(event_name, 0) + 1

    if rules is None:
        rules = collect_style_rules(document)[0]
    styled: List[str] = []
    for rule in rules:
        for item in class_names(rule.selector):
            if item not in styled:
                styled.append(item)

    state = _script_state(script_root, document)
    state_names = [item["name"] for item in state]
    state_refs: Dict[str, int] = {name: 0 for name in state_names}
    for text in document.lines:
        # One reference per binding site, not per textual occurrence.
        for name in set(_STATE_REF_RE.findall(text)):
            if name in state_refs:
                state_refs[name] = 1

    styled_but_not_used = [item for item in styled if item not in used_classes]
    used_but_unstyled = [item for item in used_classes if item not in styled]

    return {
        "components": components,
        "classes": {
            "used": sorted(set(used_classes)),
            "styled": sorted(set(styled)),
            "styledButNotUsed": sorted(set(styled_but_not_used)),
            "usedButUnstyled": sorted(set(used_but_unstyled)),
            "dynamicClassBindings": len(dynamic_bindings),
            # Class usage inferred from static attributes only; a dynamic
            # class expression may still apply an unseen class.
            "confidence": "low" if dynamic_bindings else "high",
        },
        "ids": sorted(set(ids)),
        "handlers": handlers,
        "handlerCounts": handler_counts,
        "state": sorted(state_names),
        "stateRefs": state_refs,
    }


def _string_values(properties: Dict[str, Any]) -> List[str]:
    values: List[str] = []
    for value in (properties or {}).values():
        if isinstance(value, str) and value:
            values.append(value)
    return values
