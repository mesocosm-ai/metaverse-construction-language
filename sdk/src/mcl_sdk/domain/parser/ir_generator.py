import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import List, Dict, Any, Tuple
from ..contract.cron_expression import cron_expression_error
from ..contract.diagnostics import DiagnosticItem, DiagnosticSeverity, DiagnosticStage
from ..contract.schema import (
    ASTNode,
    ExecutionIRMethod,
    ExecutionMode,
    IRNode,
    LanguageType,
    MethodNamespace,
    PollManifest,
    PollOverlapPolicy,
    PollStopCondition,
    RuntimeMode,
    ScheduleConcurrencyPolicy,
    ScheduleExecutionTargetType,
    ScheduleManifest,
    ScheduleMisfirePolicy,
    ScheduleMCSTarget,
    ScheduleSourceType,
    ScheduleStatus,
    SemanticTag,
    SourceRange,
    TriggerRuleManifest,
    TriggerRuleType,
)
from ..contract.layout import layout_to_styles
from ..contract.skill import analyze_skill_flow, is_reserved_skill_method_name
from .flow_ir import compile_flow

class IRProjector:
    def __init__(
        self,
        language_type: LanguageType,
        compatibility_profile=None,
        runtime_mode: object = RuntimeMode.LEGACY,
        compat_imports: bool = False,
    ):
        self.language_type = language_type
        self.compatibility_profile = compatibility_profile
        self.runtime_mode = RuntimeMode.parse(runtime_mode, default=RuntimeMode.LEGACY)
        self.compat_imports = bool(compat_imports)
        
    def project_render_ir(self, ast_node: ASTNode) -> IRNode:
        if self.language_type != LanguageType.MCL:
            raise ValueError("project_render_ir is only applicable for MCL language")
            
        return self._traverse_and_project_ir(ast_node)
        
    def _traverse_and_project_ir(self, ast_node: ASTNode) -> IRNode:
        node_type = "container"
        tags = []
        
        if ast_node.node_type == "component":
            node_type = "component"
            tags.append(SemanticTag.COMPONENT)
        elif ast_node.node_type == "control":
            expr = ast_node.properties.get("expression", "")
            if expr.startswith("{when:"):
                node_type = "condition"
                tags.append(SemanticTag.CONDITION)
            elif expr.startswith("{each:"):
                node_type = "loop"
                tags.append(SemanticTag.LOOP)
        elif ast_node.node_type == "text":
            node_type = "text"
            tags.append(SemanticTag.TEXT)
            
        attributes = dict(ast_node.properties.get("attributes", {}) or {})
        layout = attributes.pop("layout", None)
        ir_node = IRNode(
            node_id=ast_node.node_id,
            node_type=node_type,
            component_name=ast_node.properties.get("componentName"),
            render_role=ast_node.properties.get("renderRole"),
            semantic_tags=tags,
            attributes=attributes,
            events=ast_node.properties.get("events", {})
        )
        if layout is not None:
            # Structured component layout becomes inline styles; it never
            # reaches the DOM as an attribute.
            layout_styles, unknown_layout = layout_to_styles(layout)
            ir_node.styles = {**dict(ir_node.styles or {}), **layout_styles}
            if unknown_layout:
                ir_node.extensions = {
                    **dict(ir_node.extensions or {}),
                    "unknown_layout_keys": list(unknown_layout),
                }
        
        # Keep id, class
        if "id" in ast_node.properties:
            ir_node.attributes["id"] = ast_node.properties["id"]
        if "class" in ast_node.properties:
            ir_node.attributes["class"] = ast_node.properties["class"]
        if "expression" in ast_node.properties:
            ir_node.attributes["expression"] = ast_node.properties["expression"]
            
        # Extract new projection fields
        if "textContent" in ast_node.properties:
            ir_node.textContent = ast_node.properties["textContent"]
        elif ast_node.node_type == "text":
            ir_node.textContent = ast_node.properties.get("text", "")
        if "styles" in ast_node.properties:
            ir_node.styles = ast_node.properties["styles"]
        if "isBuiltIn" in ast_node.properties:
            ir_node.isBuiltIn = ast_node.properties["isBuiltIn"]
        if "fallback" in ast_node.properties:
            ir_node.fallback = ast_node.properties["fallback"]
        if "svgContent" in ast_node.properties:
            ir_node.svgContent = ast_node.properties["svgContent"]
            
        for child in ast_node.children:
            # For root node, we only want to project the view part into Render IR
            if ast_node.node_type == "MCL" and child.node_type != "view":
                continue
            ir_node.children.append(self._traverse_and_project_ir(child))
            
        return ir_node
        
    def project_execution_ir(self, ast_node: ASTNode) -> Tuple[List[ExecutionIRMethod], List[DiagnosticItem]]:
        if self.language_type != LanguageType.MCS:
            raise ValueError("project_execution_ir is only applicable for MCS language")

        methods = []
        diagnostics: List[DiagnosticItem] = []

        # Extract code from the script node
        script_node = next((c for c in ast_node.children if c.node_type == "script"), None)
        if not script_node:
            return methods, diagnostics

        code = script_node.properties.get("code", "")

        # Use ScriptBlockParser for robust script extraction
        from .script_parser import ScriptBlockParser

        script_parser = ScriptBlockParser()
        script_ast = script_parser.parse(code)

        for method_name, script_method in script_ast.methods.items():
            if is_reserved_skill_method_name(method_name):
                diagnostics.append(
                    self._diag(
                        "MCS-SKILL-005",
                        DiagnosticSeverity.ERROR,
                        f"保留方法名冲突: {method_name}",
                    )
                )
            method = ExecutionIRMethod(
                method_name=method_name,
                input_contract={},
                return_contract={},
                flow_steps=[],
                fallback_policies=[],
                bridge_tags=[],
                namespace=MethodNamespace.SERVICE.value,
            )
            
            # Since script_parser currently handles basic flowCode extraction
            # and desc in metadata, we map them here
            if "desc" in script_method.metadata:
                pass # can attach if needed
                
            if "input" in script_method.metadata:
                method.input_contract = script_method.metadata["input"]
                
            if "return" in script_method.metadata:
                method.return_contract = script_method.metadata["return"]
                
            if script_method.flowCode:
                analysis = analyze_skill_flow(
                    script_method.flowCode,
                    self.compatibility_profile,
                    "MCS",
                )
                method.flow_steps.append({"type": "raw_code", "code": analysis.normalized_code})
                method.bridge_tags = analysis.bridge_tags
                diagnostics.extend(self._to_diagnostics(analysis.diagnostics))
                self._apply_execution_mode(method, analysis.normalized_code, diagnostics)

            methods.append(method)

        return methods, diagnostics

    def _apply_execution_mode(
        self,
        method: ExecutionIRMethod,
        normalized_code: str,
        diagnostics: List[DiagnosticItem],
    ) -> None:
        """Compile the flow IR and record which executor may run this method.

        ``legacy`` keeps the historical compile output untouched (no new
        diagnostics).  ``compat`` fills the structured IR where possible and
        reports every gap as information; ``strict`` reports the same gaps as
        errors and marks the method unsupported so the runtime refuses it
        instead of silently falling back to ``exec``.
        """
        if self.runtime_mode == RuntimeMode.LEGACY:
            method.execution_mode = ExecutionMode.LEGACY.value
            return
        flow = compile_flow(normalized_code, inputs=method.input_contract, compat_imports=self.compat_imports)
        if flow.supported:
            method.execution_mode = ExecutionMode.STRUCTURED.value
            method.structured_ir = flow.ir
            method.required_capabilities = list(flow.capabilities)
            if flow.capabilities:
                diagnostics.append(
                    self._diag(
                        "MCS-CAP-001",
                        DiagnosticSeverity.INFORMATION,
                        f"{method.method_name}: 使用能力端口 {', '.join(flow.capabilities)}（未配置时运行期返回 CAPABILITY_UNAVAILABLE）",
                    )
                )
            return
        method.unsupported_reasons = list(flow.reasons)
        method.required_capabilities = list(flow.capabilities)
        if self.runtime_mode == RuntimeMode.STRICT:
            method.execution_mode = ExecutionMode.UNSUPPORTED.value
            severity = DiagnosticSeverity.ERROR
        else:
            method.execution_mode = ExecutionMode.LEGACY.value
            severity = DiagnosticSeverity.INFORMATION
        for reason in flow.reasons:
            diagnostics.append(
                self._diag(
                    str(reason.get("code") or "MCS-FLOW-001"),
                    severity,
                    f"{method.method_name}: {reason.get('message')}",
                    line=int(reason.get("line") or 0),
                )
            )

    def project_schedule_manifests(self, ast_node: ASTNode) -> List[ScheduleManifest]:
        if self.language_type != LanguageType.MCS:
            raise ValueError("project_schedule_manifests is only applicable for MCS language")
        script_ast = self._parse_script_ast(ast_node)
        method_names = set(script_ast.methods.keys())
        manifests: List[ScheduleManifest] = []
        for schedule_name, schedule_ast in script_ast.schedules.items():
            manifests.append(self._build_schedule_manifest(schedule_name, schedule_ast.metadata, method_names))
        return manifests

    def project_poll_manifests(self, ast_node: ASTNode) -> List[PollManifest]:
        if self.language_type != LanguageType.MCL:
            raise ValueError("project_poll_manifests is only applicable for MCL language")
        script_ast = self._parse_script_ast(ast_node)
        method_names = set(script_ast.methods.keys())
        manifests: List[PollManifest] = []
        for poll_name, poll_ast in script_ast.polls.items():
            manifests.append(self._build_poll_manifest(poll_name, poll_ast.metadata, method_names))
        return manifests

    def _parse_script_ast(self, ast_node: ASTNode):
        script_node = next((c for c in ast_node.children if c.node_type == "script"), None)
        from .script_parser import ScriptBlockParser

        return ScriptBlockParser().parse(script_node.properties.get("code", "") if script_node else "")

    def _build_schedule_manifest(
        self,
        schedule_name: str,
        metadata: Dict[str, Any],
        method_names: set[str],
    ) -> ScheduleManifest:
        trigger_data = metadata.get("trigger", {})
        invoke_data = metadata.get("invoke", {})
        policy_data = metadata.get("policy", {})
        trigger_type = TriggerRuleType(str(trigger_data.get("type", "interval")).lower())
        method_name = str(invoke_data.get("method", "")).strip()
        if method_name and method_name not in method_names:
            raise ValueError(f"Schedule target method does not exist: {method_name}")
        trigger = self._build_trigger_manifest(trigger_type, trigger_data)
        enabled = bool(policy_data.get("enabled", True))
        status = ScheduleStatus.ENABLED if enabled else ScheduleStatus.PAUSED
        return ScheduleManifest(
            task_id=schedule_name,
            space_id=str(metadata.get("space_id", "default")),
            task_name=schedule_name,
            description=str(metadata.get("desc", "")),
            source_type=ScheduleSourceType.DECLARED,
            allow_manual_edit=False,
            status=status,
            trigger=trigger,
            execution_target_type=ScheduleExecutionTargetType.MCS_SERVICE_METHOD,
            mcs_target=ScheduleMCSTarget(
                method_name=method_name,
                args_template=(
                    invoke_data.get("args", {})
                    if isinstance(invoke_data.get("args", {}), dict)
                    else {}
                ),
            ),
            method_name=method_name,
            args_template=invoke_data.get("args", {}) if isinstance(invoke_data.get("args", {}), dict) else {},
            concurrency_policy=ScheduleConcurrencyPolicy(
                str(policy_data.get("concurrency", "skip")).lower()
            ),
            misfire_policy=ScheduleMisfirePolicy(str(policy_data.get("misfire", "ignore")).lower()),
            max_retry_count=int(policy_data.get("retry", 0)),
            timeout_seconds=int(policy_data.get("timeout_seconds", 60)),
            next_trigger_at=self._resolve_first_trigger_at(trigger),
            version=1,
        )

    def _build_trigger_manifest(
        self,
        trigger_type: TriggerRuleType,
        trigger_data: Dict[str, Any],
    ) -> TriggerRuleManifest:
        timezone_name = str(trigger_data.get("timezone", "UTC"))
        if trigger_type == TriggerRuleType.ONCE:
            return TriggerRuleManifest(
                trigger_type=trigger_type,
                run_at=str(trigger_data.get("at") or trigger_data.get("run_at") or ""),
                timezone=timezone_name,
            )
        if trigger_type == TriggerRuleType.INTERVAL:
            return TriggerRuleManifest(
                trigger_type=trigger_type,
                interval_seconds=int(trigger_data.get("seconds", trigger_data.get("interval_seconds", 0))),
                timezone=timezone_name,
            )
        return TriggerRuleManifest(
            trigger_type=trigger_type,
            cron_expression=str(trigger_data.get("expression", "")),
            timezone=timezone_name,
        )

    def _resolve_first_trigger_at(self, trigger: TriggerRuleManifest) -> str:
        now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
        if trigger.trigger_type == TriggerRuleType.ONCE:
            return trigger.run_at or now.isoformat()
        if trigger.trigger_type == TriggerRuleType.INTERVAL:
            seconds = max(int(trigger.interval_seconds or 0), 1)
            return (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat()
        return self._next_cron_time(str(trigger.cron_expression or ""), now).isoformat()

    def _next_cron_time(self, expression: str, base_time: datetime) -> datetime:
        error = cron_expression_error(expression)
        if error:
            raise ValueError(error)
        fields = expression.split()
        minute_field, hour_field, day_field, month_field, weekday_field = fields
        candidate = base_time + timedelta(minutes=1)
        candidate = candidate.replace(second=0, microsecond=0)
        for _ in range(366 * 24 * 60):
            if (
                self._cron_match(minute_field, candidate.minute, 0, 59)
                and self._cron_match(hour_field, candidate.hour, 0, 23)
                and self._cron_match(day_field, candidate.day, 1, 31)
                and self._cron_match(month_field, candidate.month, 1, 12)
                and self._cron_match(weekday_field, (candidate.weekday() + 1) % 7, 0, 6)
            ):
                return candidate
            candidate += timedelta(minutes=1)
        raise ValueError(f"Unable to resolve cron expression: {expression}")

    def _cron_match(self, field: str, value: int, min_value: int, max_value: int) -> bool:
        if field == "*":
            return True
        if field.startswith("*/"):
            step = int(field[2:])
            return step > 0 and (value - min_value) % step == 0
        allowed = {
            int(part)
            for part in field.split(",")
            if part.isdigit() and min_value <= int(part) <= max_value
        }
        return value in allowed

    def _build_poll_manifest(
        self,
        poll_name: str,
        metadata: Dict[str, Any],
        method_names: set[str],
    ) -> PollManifest:
        target_data = metadata.get("target", {})
        interval_data = metadata.get("interval", {})
        policy_data = metadata.get("policy", {})
        target_method = str(target_data.get("method", "")).strip()
        if target_method and target_method not in method_names:
            raise ValueError(f"Poll target method does not exist: {target_method}")
        stop_when = str(policy_data.get("stop_when", "manual")).strip()
        stop_condition = (
            PollStopCondition.TARGET_STATE
            if stop_when and stop_when not in {"manual", "page_destroy", "max_failures"}
            else PollStopCondition(stop_when or "manual")
        )
        return PollManifest(
            poll_name=poll_name,
            target_method=target_method,
            description=str(metadata.get("desc", "")),
            interval_ms=int(interval_data.get("every_ms", 10000)),
            auto_start=bool(policy_data.get("auto_start", True)),
            pause_when_hidden=bool(policy_data.get("pause_when_hidden", True)),
            overlap_policy=PollOverlapPolicy(str(policy_data.get("overlap", "skip")).lower()),
            max_failures=int(policy_data.get("max_failures", 3)),
            stop_condition=stop_condition,
            stop_expression=stop_when if stop_condition == PollStopCondition.TARGET_STATE else None,
        )

    def _to_diagnostics(self, issues: List[Any]) -> List[DiagnosticItem]:
        return [self._diag(item.code, self._severity(item.severity), item.message) for item in issues]

    def _severity(self, raw_value: str) -> DiagnosticSeverity:
        if raw_value == "Warning":
            return DiagnosticSeverity.WARNING
        return DiagnosticSeverity.ERROR

    def _diag(
        self,
        code: str,
        severity: DiagnosticSeverity,
        message: str,
        line: int = 1,
    ) -> DiagnosticItem:
        start = max(1, int(line or 1))
        return DiagnosticItem(
            diagnostic_id=uuid.uuid4().hex,
            code=code,
            severity=severity,
            message=message,
            stage=DiagnosticStage.COMPILATION,
            source_range=SourceRange(
                start_line=start,
                start_col=0,
                end_line=start,
                end_col=0,
            ),
        )
