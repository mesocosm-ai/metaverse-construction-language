import html
import json
import re
import uuid
from typing import Any, Dict, List, Optional, Tuple

from ...domain.contract.events import normalize_event_binding
from ...domain.contract.layout import layout_to_styles
from ...domain.contract.diagnostics import (
    DiagnosticItem,
    DiagnosticSeverity,
    DiagnosticStage,
)
from ...domain.contract.chart import (
    SUPPORTED_CHART_TYPES,
    ChartComponentArtifact,
    ChartContractType,
    ChartSelectorKind,
    ChartStyleBinding,
    analyze_chart_contract,
    collect_selector_targets,
    is_chart_style_key,
    merge_chart_style_bindings,
    parse_style_literal,
)
from ...domain.contract.schema import (
    ASTNode,
    CSSStyleArtifact,
    HTMLStructureArtifact,
    JSRuntimeArtifact,
    MCLRenderArtifacts,
    PollOverlapPolicy,
    PollStopCondition,
    SourceRange,
    ViewIRNode,
)
from ...domain.contract.skill import analyze_skill_flow, is_reserved_skill_method_name
from ...domain.parser.registry import ComponentRegistry
from ...domain.parser.script_parser import ScriptBlockParser


THEME_VARIABLES = {
    "--mcl-color-text-primary": "#111111",
    "--mcl-color-text-secondary": "#666666",
    "--mcl-color-border-default": "#d9d9d9",
    "--mcl-color-bg-default": "#ffffff",
    "--mcl-color-bg-muted": "#f5f5f5",
    "--mcl-color-danger": "#d93025",
    "--mcl-radius-default": "4px",
    "--mcl-font-size-default": "14px",
}

INPUT_COMPONENT_NAMES = {
    "input",
    "text_input",
    "textarea",
    "select",
    "radio",
    "checkbox",
    "time_select",
    "upload",
}


def apply_chart_artifacts(root: Any, chart_map: Dict[str, Dict[str, Any]]) -> None:
    """把 chart 的 container_styles 与 chart_styles 合入节点树（按 node_id 匹配）。

    兼容 ViewIRNode 与 IRNode：二者均含 node_id/styles/extensions/children。
    chart_map 使用 model_dump(mode="json") 后的 dict 形态，避免 pydantic model 与 dict 混用。
    """
    if root is None:
        return
    chart = chart_map.get(root.node_id)
    if chart:
        root.styles.update(chart.get("container_styles") or {})
        root.extensions["chart"] = {
            **root.extensions.get("chart", {}),
            "chart_type": chart.get("chart_type"),
            "title": chart.get("title"),
            "empty_text": chart.get("empty_text"),
            "contract_type": chart.get("contract_type"),
            "is_valid": chart.get("is_valid"),
            "chart_styles": chart.get("chart_styles") or {},
        }
    for child in root.children:
        apply_chart_artifacts(child, chart_map)


def mark_user_styled_nodes(root: Any, styled_node_ids: set[str]) -> None:
    """给在 <style> 中定义过样式的节点打 data-mcl-user-styled 标记。

    浏览器侧据此跳过 SDK 默认样式（ThemeInjector 的 :where(.mcl-builtin-*) 兜底）。
    """
    if root is None:
        return
    if root.node_id in styled_node_ids:
        root.attributes["data-mcl-user-styled"] = "true"
    for child in root.children:
        mark_user_styled_nodes(child, styled_node_ids)


class ViewCompiler:
    def __init__(self, state_lookup: Optional[Dict[str, Any]] = None) -> None:
        self.state_lookup = state_lookup or {}
        self.component_plan: List[Dict[str, Any]] = []
        self.anchor_list: List[Dict[str, Any]] = []
        self.binding_graph: List[Dict[str, Any]] = []
        self.event_table: List[Dict[str, Any]] = []
        self.condition_plan: List[Dict[str, Any]] = []
        self.loop_plan: List[Dict[str, Any]] = []
        self.diagnostics: List[DiagnosticItem] = []
        self.chart_components: List[ChartComponentArtifact] = []
        self.component_index: Dict[str, Dict[str, set[str]]] = {
            "id": {},
            "class": {},
            "component": {},
        }

    def compile(self, view_node: ASTNode) -> Tuple[ViewIRNode, HTMLStructureArtifact]:
        view_ir = self._compile_node(view_node)
        structure = HTMLStructureArtifact(
            template_text=self._render_node(view_ir),
            component_instance_plan=self.component_plan,
            anchor_list=self.anchor_list,
        )
        return view_ir, structure

    def _compile_node(self, node: ASTNode) -> ViewIRNode:
        if node.node_type == "view":
            return self._compile_view_root(node)
        if node.node_type == "component":
            return self._compile_component(node)
        if node.node_type == "control":
            return self._compile_control(node)
        return self._compile_text(node)

    def _compile_view_root(self, node: ASTNode) -> ViewIRNode:
        children = [self._compile_node(child) for child in node.children]
        return ViewIRNode(
            node_id=node.node_id,
            node_kind="container",
            target_html_tag="div",
            static_attributes={"class": "mcl-page-root"},
            default_css_classes=["mcl-page-root"],
            children=children,
        )

    def _compile_component(self, node: ASTNode) -> ViewIRNode:
        name = node.properties.get("componentName", "")
        render_role = node.properties.get("renderRole")
        effective_component_name = render_role or name
        metadata = ComponentRegistry.get_metadata(effective_component_name)
        static_attributes = dict(node.properties.get("attributes", {}))
        if name in INPUT_COMPONENT_NAMES and "model" in static_attributes:
            self.diagnostics.append(
                self._make_diag(
                    "MCL-INPUT-LEGACY-001",
                    f"输入组件 `{name}` 的 `model` 绑定已废弃，请统一改为 `self.get_view_component(\"组件ID\").input_context`。",
                    DiagnosticSeverity.WARNING,
                    node.source_range,
                )
            )
            static_attributes.pop("model", None)
        if effective_component_name == "button":
            static_attributes.setdefault("type", "button")
        if name == "time_select":
            static_attributes.setdefault("type", "time")
        if name in {"input", "text_input"}:
            static_attributes.setdefault("type", static_attributes.get("type", "text"))
        if name == "text_input":
            self.diagnostics.append(
                self._make_diag(
                    "MCL-INPUT-DEPRECATED-001",
                    "组件 `[text_input]` 已废弃，请改用符合 HTML 行业规范的 `[input]`。",
                    DiagnosticSeverity.WARNING,
                    node.source_range,
                )
            )
        self._merge_identity_attrs(node, static_attributes)
        default_classes = self._merge_css_classes(
            metadata.get("default_css_classes", []),
            static_attributes.pop("class", None),
        )
        if default_classes:
            static_attributes["class"] = " ".join(default_classes)
        dynamic_slots = self._collect_dynamic_slots(node, name)
        event_defs = self._collect_events(node, metadata)
        extensions = self._build_component_extensions(node, name, static_attributes)
        text_content = node.properties.get("textContent")
        if text_content is None:
            text_content = node.properties.get("text")
        if text_content is None:
            text_content = static_attributes.get("text")
        layout = static_attributes.pop("layout", None)
        layout_styles: Dict[str, Any] = {}
        if layout is not None:
            layout_styles, unknown_layout = layout_to_styles(layout)
            if unknown_layout:
                self.diagnostics.append(
                    self._make_diag(
                        "MCL-LAYOUT-001",
                        f"layout 中无法识别的键: {', '.join(str(item) for item in unknown_layout)}",
                        node.source_range,
                    )
                )
        view_node = ViewIRNode(
            node_id=node.node_id,
            node_kind="component",
            component_name=name,
            render_role=render_role,
            target_html_tag=metadata.get("target_tag", "div"),
            static_attributes=static_attributes,
            styles=layout_styles,
            dynamic_slots=dynamic_slots,
            event_definitions=event_defs,
            default_css_classes=metadata.get("default_css_classes", []),
            fallback_strategy=metadata.get("fallback_strategy", "render-universal-container"),
            text_content=text_content,
            extensions=extensions,
            children=[self._compile_node(child) for child in node.children],
        )
        self._record_component(view_node)
        return view_node

    def _build_component_extensions(
        self,
        node: ASTNode,
        name: str,
        static_attributes: Dict[str, Any],
    ) -> Dict[str, Any]:
        if name != "chart":
            return {}
        chart_type = str(static_attributes.get("type", "line")).strip().lower()
        if chart_type not in SUPPORTED_CHART_TYPES:
            self.diagnostics.append(
                self._make_diag(
                    "MCL-CHART-TYPE-001",
                    f"不支持的图表类型: {chart_type}",
                    DiagnosticSeverity.ERROR,
                    node.source_range,
                )
            )
        analysis = analyze_chart_contract(chart_type, static_attributes.get("data"), self.state_lookup)
        self.diagnostics.extend(
            self._make_chart_diag(item, node.source_range) for item in analysis.diagnostics
        )
        artifact = ChartComponentArtifact(
            node_id=node.node_id,
            component_id=static_attributes.get("id"),
            component_class=static_attributes.get("class"),
            chart_type=chart_type,
            title=static_attributes.get("title"),
            empty_text=static_attributes.get("empty_text"),
            contract_type=analysis.contract_type,
            is_valid=analysis.is_valid,
            normalized_data=analysis.normalized_data,
            data_binding_expression=static_attributes.get("data")
            if isinstance(static_attributes.get("data"), str)
            else None,
        )
        self.chart_components.append(artifact)
        return {
            "chart": {
                "chart_type": chart_type,
                "title": static_attributes.get("title"),
                "empty_text": static_attributes.get("empty_text"),
                "contract_type": analysis.contract_type.value,
                "is_valid": analysis.is_valid,
            }
        }

    def _compile_control(self, node: ASTNode) -> ViewIRNode:
        expr = node.properties.get("expression", "")
        if expr.startswith("{when:"):
            return self._compile_when(node, expr)
        return self._compile_each(node, expr)

    def _compile_when(self, node: ASTNode, expr: str) -> ViewIRNode:
        condition = expr[6:-1].strip()
        anchor_name = f"when:{node.node_id}"
        self.anchor_list.extend(
            [
                self._make_anchor(anchor_name, "condition-start", node.node_id),
                self._make_anchor(anchor_name, "condition-end", node.node_id),
            ]
        )
        self.condition_plan.append(
            {"block_id": node.node_id, "expression": condition, "anchor_name": anchor_name}
        )
        self.binding_graph.append(
            self._make_binding(node.node_id, "condition", node.node_id, "condition", condition)
        )
        return ViewIRNode(
            node_id=node.node_id,
            node_kind="condition",
            dynamic_slots=[{"slot": "condition", "expression": condition}],
            children=[self._compile_node(child) for child in node.children],
        )

    def _compile_each(self, node: ASTNode, expr: str) -> ViewIRNode:
        source_expr, alias, key_expr = self._parse_each(expr)
        anchor_name = f"loop:{node.node_id}"
        self.anchor_list.extend(
            [
                self._make_anchor(anchor_name, "loop-start", node.node_id),
                self._make_anchor(anchor_name, "loop-end", node.node_id),
            ]
        )
        self.loop_plan.append(
            {
                "block_id": node.node_id,
                "source_expression": source_expr,
                "alias": alias,
                "key_expression": key_expr,
                "anchor_name": anchor_name,
            }
        )
        self.binding_graph.append(
            self._make_binding(node.node_id, "loop", node.node_id, "items", source_expr)
        )
        return ViewIRNode(
            node_id=node.node_id,
            node_kind="loop",
            dynamic_slots=[
                {"slot": "items", "expression": source_expr},
                {"slot": "alias", "expression": alias},
                {"slot": "key", "expression": key_expr},
            ],
            children=[self._compile_node(child) for child in node.children],
        )

    def _compile_text(self, node: ASTNode) -> ViewIRNode:
        text = node.properties.get("text", "")
        dynamic_slots: List[Dict[str, Any]] = []
        if self._is_dynamic_expr(text):
            dynamic_slots.append({"slot": "textContent", "expression": self._unwrap_expr(text)})
            self.binding_graph.append(
                self._make_binding(node.node_id, "text", node.node_id, "textContent", text)
            )
        return ViewIRNode(
            node_id=node.node_id,
            node_kind="text",
            text_content=text,
            dynamic_slots=dynamic_slots,
        )

    def _merge_identity_attrs(self, node: ASTNode, attrs: Dict[str, Any]) -> None:
        if "id" in node.properties:
            attrs["id"] = node.properties["id"]
        if "class" in node.properties:
            attrs["class"] = node.properties["class"]

    def _merge_css_classes(self, base: List[str], custom: Optional[str]) -> List[str]:
        classes = list(base)
        if custom:
            classes.extend(part for part in str(custom).split() if part)
        return classes

    def _collect_dynamic_slots(self, node: ASTNode, component_name: str) -> List[Dict[str, Any]]:
        slots = []
        attrs = node.properties.get("attributes", {})
        for key, value in attrs.items():
            if key == "text" or not self._is_dynamic_expr(value):
                continue
            expression = self._unwrap_expr(value)
            slots.append({"slot": key, "expression": expression})
            self.binding_graph.append(
                self._make_binding(node.node_id, "attribute", node.node_id, key, expression)
            )
        text_content = node.properties.get("textContent")
        if self._is_dynamic_expr(text_content):
            expression = self._unwrap_expr(text_content)
            slots.append({"slot": "textContent", "expression": expression})
            self.binding_graph.append(
                self._make_binding(node.node_id, "text", node.node_id, "textContent", expression)
            )
        return slots

    def _collect_events(self, node: ASTNode, metadata: Dict[str, Any]) -> List[Dict[str, Any]]:
        event_defs = []
        for event_name, raw_handler in node.properties.get("events", {}).items():
            handler, bubble = normalize_event_binding(raw_handler)
            if not handler:
                self.diagnostics.append(
                    self._make_diag(
                        "MCL-EVENT-001",
                        f"事件 {event_name} 缺少 handler",
                        DiagnosticSeverity.ERROR,
                        node.source_range,
                    )
                )
                continue
            dom_event = event_name[2:].lower() if event_name.startswith("on") else event_name
            event_def = {
                "event_id": f"evt_{node.node_id}_{dom_event}",
                "target_node_id": node.node_id,
                "event_name": dom_event,
                "method_name": handler,
                "bubble": bubble,
                "component_name": node.properties.get("componentName"),
                "mutex_policy": "component",
                "supported": dom_event in metadata.get("supported_events", []),
            }
            event_defs.append(event_def)
            self.event_table.append(event_def)
        return event_defs

    def _record_component(self, node: ViewIRNode) -> None:
        instance_key = node.static_attributes.get("id") or node.node_id
        self.component_plan.append(
            {
                "node_id": node.node_id,
                "component_name": node.component_name,
                "target_html_tag": node.target_html_tag,
                "instance_key": instance_key,
                "fallback_strategy": node.fallback_strategy,
            }
        )
        self._index_component(node)

    def _index_component(self, node: ViewIRNode) -> None:
        component_name = node.component_name or ""
        self.component_index["component"].setdefault(component_name, set()).add(node.node_id)
        component_id = node.static_attributes.get("id")
        if component_id:
            self.component_index["id"].setdefault(str(component_id), set()).add(node.node_id)
        for class_name in str(node.static_attributes.get("class", "")).split():
            self.component_index["class"].setdefault(class_name, set()).add(node.node_id)

    def _render_node(self, node: ViewIRNode) -> str:
        if node.node_kind == "container":
            attrs = self._render_attrs(node.node_id, node.static_attributes)
            children = "".join(self._render_node(child) for child in node.children)
            return f"<div{attrs}>{children}</div>"
        if node.node_kind == "text":
            return html.escape(self._render_text_value(node.text_content))
        if node.node_kind == "condition":
            children = "".join(self._render_node(child) for child in node.children)
            return f"<!-- mcl:when:start:{node.node_id} -->{children}<!-- mcl:when:end:{node.node_id} -->"
        if node.node_kind == "loop":
            return f"<!-- mcl:each:start:{node.node_id} --><!-- mcl:each:end:{node.node_id} -->"
        attrs = self._render_attrs(node.node_id, node.static_attributes, node.event_definitions)
        content = self._render_component_content(node)
        tag = node.target_html_tag or "div"
        return f"<{tag}{attrs}>{content}</{tag}>"

    def _render_attrs(
        self,
        node_id: str,
        attrs: Dict[str, Any],
        events: Optional[List[Dict[str, Any]]] = None,
    ) -> str:
        items = [f' data-mcl-node="{html.escape(node_id)}"']
        for key, value in attrs.items():
            if key == "text":
                continue
            items.append(f' {key}="{html.escape(str(value))}"')
        for event in events or []:
            items.append(
                f' data-mcl-event-{event["event_name"]}="{html.escape(event["method_name"])}"'
            )
        return "".join(items)

    def _render_component_content(self, node: ViewIRNode) -> str:
        text_value = self._render_text_value(node.text_content)
        child_html = "".join(self._render_node(child) for child in node.children)
        return f"{html.escape(text_value)}{child_html}"

    def _render_text_value(self, text: Optional[str]) -> str:
        if not text or self._is_dynamic_expr(text):
            return ""
        return str(text)

    def _parse_each(self, expr: str) -> Tuple[str, str, str]:
        content = expr[6:-1].strip()
        match = re.match(r"(.+?)\s+as\s+([a-zA-Z_]\w*)(?:\s+key\s+(.+))?$", content)
        if match:
            return match.group(1).strip(), match.group(2).strip(), (match.group(3) or "").strip()
        return content, "item", ""

    def _make_anchor(self, name: str, anchor_type: str, owner: str) -> Dict[str, str]:
        return {"anchor_id": f"{anchor_type}:{owner}", "anchor_name": name, "anchor_type": anchor_type}

    def _make_binding(
        self,
        binding_id: str,
        binding_kind: str,
        target_node_id: str,
        target_field: str,
        expression: str,
    ) -> Dict[str, Any]:
        return {
            "binding_id": f"bind_{binding_id}_{target_field}",
            "binding_kind": binding_kind,
            "target_node_id": target_node_id,
            "target_field": target_field,
            "expression": self._unwrap_expr(expression),
            "dependency_paths": self._dependency_paths(expression),
            "fallback_value": "",
        }

    def _dependency_paths(self, expression: str) -> List[str]:
        expr = self._unwrap_expr(expression)
        matches = re.findall(r"[a-zA-Z_]\w*(?:\.[a-zA-Z_]\w*)*", expr)
        reserved = {"True", "False", "None", "and", "or", "not", "as", "key"}
        return [self._normalize_dependency_path(item) for item in matches if item not in reserved]

    def _unwrap_expr(self, value: Any) -> str:
        text = "" if value is None else str(value).strip()
        if text.startswith("{{") and text.endswith("}}"):
            return text[2:-2].strip()
        if text.startswith("$self."):
            return text[6:]
        if text.startswith("self."):
            return text[5:]
        if text.startswith("$"):
            return text[1:]
        return text

    def _normalize_dependency_path(self, value: str) -> str:
        return value.removeprefix("self.")

    def _is_dynamic_expr(self, value: Any) -> bool:
        if value is None:
            return False
        text = str(value).strip()
        return text.startswith("$") or (text.startswith("{{") and text.endswith("}}"))

    def _make_diag(
        self,
        code: str,
        message: str,
        severity: DiagnosticSeverity,
        source_range: Optional[SourceRange],
    ) -> DiagnosticItem:
        return DiagnosticItem(
            diagnostic_id=uuid.uuid4().hex,
            code=code,
            severity=severity,
            message=message,
            stage=DiagnosticStage.COMPILATION,
            source_range=source_range or SourceRange(start_line=1, start_col=0, end_line=1, end_col=0),
        )

    def _make_chart_diag(
        self,
        payload: Dict[str, str],
        source_range: Optional[SourceRange],
    ) -> DiagnosticItem:
        severity = DiagnosticSeverity.WARNING if payload.get("severity") == "Warning" else DiagnosticSeverity.ERROR
        return self._make_diag(
            payload["code"],
            payload["message"],
            severity,
            source_range,
        )


class StyleCompiler:
    def __init__(self, page_namespace: str, component_index: Dict[str, Dict[str, set[str]]]) -> None:
        self.page_namespace = page_namespace
        self.component_index = component_index
        self.diagnostics: List[DiagnosticItem] = []

    def compile(self, style_node: Optional[ASTNode]) -> CSSStyleArtifact:
        rule_index = []
        css_lines = [self._theme_css()]
        chart_bindings: List[ChartStyleBinding] = []
        ordered_rules: List[Tuple[int, int, str]] = []
        styled_nodes: set[str] = set()
        for order, selector_node in enumerate(style_node.children if style_node else []):
            selector = selector_node.properties.get("selector", "")
            props = selector_node.properties.get("properties", {})
            compiled_selector, priority, selector_kind, selector_value = self._compile_selector(selector)
            if not compiled_selector:
                self.diagnostics.append(
                    self._make_diag(
                        "MCL-STYLE-001",
                        f"无法识别样式选择器: {selector}",
                        selector_node.source_range,
                    )
                )
                continue
            target_nodes = collect_selector_targets(selector_kind, selector_value, self.component_index)
            container_props, chart_props = self._split_chart_props(props, target_nodes)
            if container_props or chart_props:
                styled_nodes.update(target_nodes)
            if chart_props:
                if not target_nodes or not self._targets_are_all_charts(target_nodes):
                    self.diagnostics.append(
                        self._make_chart_misuse_diag(selector, selector_node.source_range)
                    )
                else:
                    chart_bindings.append(
                        ChartStyleBinding(
                            selector_source=selector,
                            selector_kind=selector_kind,
                            priority=priority,
                            order=order,
                            container_styles=container_props,
                            chart_styles=chart_props,
                            target_node_ids=sorted(target_nodes),
                        )
                    )
            if container_props:
                ordered_rules.append(
                    (
                        self._priority_rank(priority),
                        order,
                        self._to_css_rule(compiled_selector, container_props),
                    )
                )
            rule_index.append(
                {
                    "selector_source": selector,
                    "selector": compiled_selector,
                    "priority": priority,
                    "property_count": len(props),
                }
            )
        ordered_rules.sort(key=lambda item: (item[0], item[1]))
        css_lines.extend(rule for _, _, rule in ordered_rules)
        return CSSStyleArtifact(
            page_namespace=self.page_namespace,
            theme_variables=THEME_VARIABLES,
            css_text="\n".join(line for line in css_lines if line),
            rule_index_table=rule_index,
            priority_strategy=["DEFAULT", "COMPONENT", "CLASS", "ID"],
            chart_style_bindings=[item.model_dump(mode="json") for item in chart_bindings],
            styled_node_ids=sorted(styled_nodes),
        )

    def _compile_selector(
        self,
        selector: str,
    ) -> Tuple[str, str, ChartSelectorKind, str]:
        selector = selector.strip()
        ns = f".{self.page_namespace}"
        base_selector, pseudo_suffix = self._split_selector_pseudo(selector)
        if not base_selector:
            return "", "", ChartSelectorKind.COMPONENT, ""
        if base_selector.startswith("[") and base_selector.endswith("]"):
            name = base_selector[1:-1].strip()
            if not name:
                return "", "", ChartSelectorKind.COMPONENT, ""
            return (
                f"{ns} [data-mcl-component=\"{name}\"]{pseudo_suffix}",
                "COMPONENT",
                ChartSelectorKind.COMPONENT,
                name,
            )
        if base_selector.startswith("{"):
            try:
                data = json.loads(base_selector)
            except json.JSONDecodeError:
                return "", "", ChartSelectorKind.COMPONENT, ""
            if "id" in data:
                return f"{ns} #{data['id']}{pseudo_suffix}", "ID", ChartSelectorKind.ID, str(data["id"])
            if "class" in data:
                return f"{ns} .{data['class']}{pseudo_suffix}", "CLASS", ChartSelectorKind.CLASS, str(data["class"])
        if base_selector.startswith("#"):
            return f"{ns} {base_selector}{pseudo_suffix}", "ID", ChartSelectorKind.ID, base_selector[1:]
        if base_selector.startswith("."):
            return f"{ns} {base_selector}{pseudo_suffix}", "CLASS", ChartSelectorKind.CLASS, base_selector[1:]
        if re.match(r"^[a-zA-Z_][\w-]*$", base_selector):
            return (
                f"{ns} [data-mcl-component=\"{base_selector}\"]{pseudo_suffix}",
                "COMPONENT",
                ChartSelectorKind.COMPONENT,
                base_selector,
            )
        return "", "", ChartSelectorKind.COMPONENT, ""

    def _priority_rank(self, priority: str) -> int:
        return {
            "COMPONENT": 0,
            "CLASS": 1,
            "ID": 2,
        }.get(priority, 0)

    def _split_selector_pseudo(self, selector: str) -> Tuple[str, str]:
        if not selector:
            return "", ""
        if selector.startswith("["):
            closing_index = selector.find("]")
            if closing_index == -1:
                return "", ""
            base_selector = selector[: closing_index + 1].strip()
            pseudo_suffix = selector[closing_index + 1 :].strip()
            if pseudo_suffix and not pseudo_suffix.startswith(":"):
                return "", ""
            return base_selector, pseudo_suffix
        if selector.startswith("{"):
            closing_index = selector.rfind("}")
            if closing_index == -1:
                return "", ""
            base_selector = selector[: closing_index + 1].strip()
            pseudo_suffix = selector[closing_index + 1 :].strip()
            if pseudo_suffix and not pseudo_suffix.startswith(":"):
                return "", ""
            return base_selector, pseudo_suffix
        if ":" not in selector:
            return selector, ""
        base_selector, pseudo_suffix = selector.split(":", 1)
        if not base_selector.strip():
            return "", ""
        return base_selector.strip(), f":{pseudo_suffix.strip()}"

    def _to_css_rule(self, selector: str, props: Dict[str, Any]) -> str:
        body = "\n".join(f"  {key}: {value};" for key, value in props.items())
        return f"{selector} {{\n{body}\n}}"

    def _split_chart_props(
        self,
        props: Dict[str, Any],
        target_nodes: Optional[set[str]] = None,
    ) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        container_props: Dict[str, Any] = {}
        chart_props: Dict[str, Any] = {}
        svg_nodes = self.component_index.get("component", {}).get("svg", set())
        is_svg_rule = bool((target_nodes or set()) & svg_nodes)
        for key, value in props.items():
            parsed_value = parse_style_literal(value)
            if is_chart_style_key(key):
                chart_props[key] = parsed_value
            elif is_svg_rule and key == "content":
                # SVG content is transported through the semantic rewriter
                # into IR.svgContent.  It is markup, not a CSS declaration;
                # emitting it here produces an invalid CSS value and can make
                # the browser discard the surrounding rule.
                continue
            else:
                container_props[key] = value
        return container_props, chart_props

    def _targets_are_all_charts(self, target_nodes: set[str]) -> bool:
        chart_nodes = self.component_index.get("component", {}).get("chart", set())
        return bool(target_nodes) and target_nodes.issubset(chart_nodes)

    def _theme_css(self) -> str:
        body = "\n".join(f"  {key}: {value};" for key, value in THEME_VARIABLES.items())
        return f":root,\n.mcl-theme-default {{\n{body}\n}}"

    def _make_diag(
        self,
        code: str,
        message: str,
        source_range: Optional[SourceRange],
    ) -> DiagnosticItem:
        return DiagnosticItem(
            diagnostic_id=uuid.uuid4().hex,
            code=code,
            severity=DiagnosticSeverity.WARNING,
            message=message,
            stage=DiagnosticStage.COMPILATION,
            source_range=source_range or SourceRange(start_line=1, start_col=0, end_line=1, end_col=0),
        )

    def _make_chart_misuse_diag(
        self,
        selector: str,
        source_range: Optional[SourceRange],
    ) -> DiagnosticItem:
        return DiagnosticItem(
            diagnostic_id=uuid.uuid4().hex,
            code="MCL-CHART-STYLE-001",
            severity=DiagnosticSeverity.ERROR,
            message=f"`chart-` 样式只能绑定到 chart 组件，当前选择器非法: {selector}",
            stage=DiagnosticStage.COMPILATION,
            source_range=source_range or SourceRange(start_line=1, start_col=0, end_line=1, end_col=0),
        )


class RuntimeCompiler:
    def __init__(self, parser: Optional[ScriptBlockParser] = None, compatibility_profile=None) -> None:
        self.script_parser = parser or ScriptBlockParser()
        self.compatibility_profile = compatibility_profile
        self.diagnostics: List[DiagnosticItem] = []

    def compile(
        self,
        script_node: Optional[ASTNode],
        event_table: List[Dict[str, Any]],
        binding_graph: List[Dict[str, Any]],
        condition_plan: List[Dict[str, Any]],
        loop_plan: List[Dict[str, Any]],
    ) -> JSRuntimeArtifact:
        script_ast = self.script_parser.parse(script_node.properties.get("code", "") if script_node else "")
        method_table = self._build_method_table(script_ast.methods)
        self._validate_events(event_table, method_table, script_node)
        poll_plan = self._build_poll_plan(script_ast, method_table, script_node)
        return JSRuntimeArtifact(
            page_initial_state=script_ast.state,
            method_table=method_table,
            event_table=event_table,
            binding_graph=binding_graph,
            condition_block_plan=condition_plan,
            loop_block_plan=loop_plan,
            service_bridge_plan=self._build_service_bridge_plan(method_table),
            poll_plan=poll_plan,
        )

    def _build_method_table(self, methods: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
        result = {}
        for name, method in methods.items():
            if is_reserved_skill_method_name(name):
                self.diagnostics.append(
                    DiagnosticItem(
                        diagnostic_id=uuid.uuid4().hex,
                        code="MCL-SKILL-005",
                        severity=DiagnosticSeverity.ERROR,
                        message=f"保留方法名冲突: {name}",
                        stage=DiagnosticStage.COMPILATION,
                        source_range=SourceRange(start_line=1, start_col=0, end_line=1, end_col=0),
                    )
                )
            analysis = analyze_skill_flow(
                method.flowCode,
                self.compatibility_profile,
                "MCL",
            )
            self.diagnostics.extend(
                self._skill_diag(item.code, item.severity, item.message) for item in analysis.diagnostics
            )
            result[name] = {
                "method_name": name,
                "description": method.metadata.get("desc", ""),
                "input_contract": method.metadata.get("input", {}),
                "return_contract": method.metadata.get("return", {}),
                "flow_steps": [{"type": "python_flow", "code": analysis.normalized_code}],
                "bridge_tags": analysis.bridge_tags,
                "is_async": "await " in analysis.normalized_code,
            }
        return result

    def _validate_events(
        self,
        event_table: List[Dict[str, Any]],
        method_table: Dict[str, Dict[str, Any]],
        script_node: Optional[ASTNode],
    ) -> None:
        for event in event_table:
            target_method = self._extract_event_target_method_name(event["method_name"])
            if target_method in method_table:
                continue
            self.diagnostics.append(
                DiagnosticItem(
                    diagnostic_id=uuid.uuid4().hex,
                    code="MCL-RUNTIME-001",
                    severity=DiagnosticSeverity.ERROR,
                    message=f"事件绑定方法不存在: {event['method_name']}",
                    stage=DiagnosticStage.COMPILATION,
                    source_range=(
                        script_node.source_range
                        if script_node and script_node.source_range
                        else SourceRange(start_line=1, start_col=0, end_line=1, end_col=0)
                    ),
                )
            )

    def _extract_event_target_method_name(self, raw_method_name: Any) -> str:
        text = str(raw_method_name or "").strip()
        if not text:
            return ""
        match = re.match(r"^([a-zA-Z_]\w*)\s*\(", text)
        if match:
            return match.group(1)
        return text

    def _build_service_bridge_plan(
        self,
        method_table: Dict[str, Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        plan = []
        for method_name, method in method_table.items():
            code = method["flow_steps"][0]["code"]
            for bridge_call in re.findall(r"(?:await\s+)?mcs\.([a-zA-Z_]\w*)\(", code):
                plan.append(
                    {
                        "instruction_id": f"svc_{method_name}_{bridge_call}",
                        "method_name": bridge_call,
                        "source_method_name": method_name,
                    }
                )
        return plan

    def _build_poll_plan(
        self,
        script_ast: Any,
        method_table: Dict[str, Dict[str, Any]],
        script_node: Optional[ASTNode],
    ) -> List[Dict[str, Any]]:
        plan = []
        for poll_name, poll_ast in script_ast.polls.items():
            target = poll_ast.metadata.get("target", {})
            interval = poll_ast.metadata.get("interval", {})
            policy = poll_ast.metadata.get("policy", {})
            method_name = str(target.get("method", "")).strip()
            if method_name not in method_table:
                self._append_runtime_error(
                    f"轮询目标方法不存在: {method_name or poll_name}",
                    script_node,
                )
                continue
            bridge_tags = method_table[method_name].get("bridge_tags") or []
            if any(str(tag).endswith("trigger_agent_session") for tag in bridge_tags):
                self._append_runtime_error(
                    f"轮询方法不能触发 Agent 会话: {method_name}",
                    script_node,
                )
                continue
            interval_ms = int(interval.get("every_ms", 10000))
            if interval_ms < 3000:
                self._append_runtime_error(
                    f"轮询间隔过小: {poll_name}",
                    script_node,
                )
                continue
            stop_when = str(policy.get("stop_when", "manual")).strip()
            stop_condition = (
                PollStopCondition.TARGET_STATE.value
                if stop_when and stop_when not in {"manual", "page_destroy", "max_failures"}
                else PollStopCondition(stop_when or "manual").value
            )
            plan.append(
                {
                    "poll_name": poll_name,
                    "target_method": method_name,
                    "description": str(poll_ast.metadata.get("desc", "")),
                    "interval_ms": interval_ms,
                    "auto_start": bool(policy.get("auto_start", True)),
                    "pause_when_hidden": bool(policy.get("pause_when_hidden", True)),
                    "overlap_policy": PollOverlapPolicy(
                        str(policy.get("overlap", "skip")).lower()
                    ).value,
                    "max_failures": int(policy.get("max_failures", 3)),
                    "stop_condition": stop_condition,
                    "stop_expression": (
                        stop_when if stop_condition == PollStopCondition.TARGET_STATE.value else None
                    ),
                }
            )
        return plan

    def _append_runtime_error(self, message: str, script_node: Optional[ASTNode]) -> None:
        self.diagnostics.append(
            DiagnosticItem(
                diagnostic_id=uuid.uuid4().hex,
                code="MCL-RUNTIME-002",
                severity=DiagnosticSeverity.ERROR,
                message=message,
                stage=DiagnosticStage.COMPILATION,
                source_range=(
                    script_node.source_range
                    if script_node and script_node.source_range
                    else SourceRange(start_line=1, start_col=0, end_line=1, end_col=0)
                ),
            )
        )

    def _skill_diag(self, code: str, severity: str, message: str) -> DiagnosticItem:
        return DiagnosticItem(
            diagnostic_id=uuid.uuid4().hex,
            code=code,
            severity=DiagnosticSeverity.WARNING if severity == "Warning" else DiagnosticSeverity.ERROR,
            message=message,
            stage=DiagnosticStage.COMPILATION,
            source_range=SourceRange(start_line=1, start_col=0, end_line=1, end_col=0),
        )


class MCLCompilerService:
    def compile(
        self,
        root: ASTNode,
        contract_version: str,
        page_namespace: str,
        compatibility_profile=None,
    ) -> Tuple[MCLRenderArtifacts, List[DiagnosticItem]]:
        view_node = self._find_section(root, "view")
        style_node = self._find_section(root, "style")
        script_node = self._find_section(root, "script")
        initial_state = self._extract_initial_state(script_node)
        view_compiler = ViewCompiler(initial_state)
        view_ir, structure = view_compiler.compile(view_node)
        style_compiler = StyleCompiler(page_namespace, view_compiler.component_index)
        style = style_compiler.compile(style_node)
        chart_bindings = [ChartStyleBinding.model_validate(item) for item in style.chart_style_bindings]
        chart_components = merge_chart_style_bindings(view_compiler.chart_components, chart_bindings)
        apply_chart_artifacts(
            view_ir,
            {item.node_id: item.model_dump(mode="json") for item in chart_components},
        )
        runtime_compiler = RuntimeCompiler(compatibility_profile=compatibility_profile)
        runtime = runtime_compiler.compile(
            script_node,
            view_compiler.event_table,
            view_compiler.binding_graph,
            view_compiler.condition_plan,
            view_compiler.loop_plan,
        )
        artifacts = MCLRenderArtifacts(
            contract_version=contract_version,
            view_ir_root=view_ir,
            structure=structure,
            style=style,
            runtime=runtime,
            chart_components=[item.model_dump(mode="json") for item in chart_components],
        )
        diagnostics = []
        diagnostics.extend(view_compiler.diagnostics)
        diagnostics.extend(style_compiler.diagnostics)
        diagnostics.extend(runtime_compiler.diagnostics)
        return artifacts, diagnostics

    def _find_section(self, root: ASTNode, name: str) -> Optional[ASTNode]:
        return next((child for child in root.children if child.node_type == name), None)

    def _extract_initial_state(self, script_node: Optional[ASTNode]) -> Dict[str, Any]:
        if not script_node:
            return {}
        script_ast = ScriptBlockParser().parse(script_node.properties.get("code", ""))
        return dict(script_ast.state)
