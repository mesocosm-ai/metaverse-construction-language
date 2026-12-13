import uuid
from typing import Optional, List, Dict, Any
from .snapshot import CompileSnapshot, CompileStatus
from ...domain.contract.schema import LanguageType
from ...domain.contract.compatibility import CompatibilityProfileRegistry
from ...domain.contract.diagnostics import (
    DiagnosticItem,
    DiagnosticSeverity,
    DiagnosticStage,
)
from ...domain.parser.lexer import SourceCursor, Lexer
from ...domain.parser.parser import Parser
from ...domain.parser.recovery import NodeRecoveryEngine
from ...domain.parser.ir_generator import IRProjector
from ..compatibility.normalizer import SourceNormalizer
from .mcl_compiler import MCLCompilerService, apply_chart_artifacts, mark_user_styled_nodes
from ...domain.contract.schema import SourceRange

class CompileRequest:
    def __init__(
        self,
        source_code: str,
        language_type: LanguageType,
        contract_version: str,
        profile_name: str,
        target: str,
        page_namespace: Optional[str] = None,
        runtime_mode: object = "legacy",
        compat_imports: bool = False,
    ):
        self.request_id = uuid.uuid4().hex
        self.source_code = source_code
        self.language_type = language_type
        self.contract_version = contract_version
        self.profile_name = profile_name
        self.target = target
        # A page-compilable caller supplies a stable namespace derived from the
        # route and source hash so per-page CSS never collides.
        self.page_namespace = page_namespace
        # ``legacy`` keeps the pre-v2 compile output.  ``compat``/``strict``
        # additionally project every method into the structured execution IR
        # and record which executor may run it.
        self.runtime_mode = str(getattr(runtime_mode, "value", runtime_mode) or "legacy")
        # Opt-in lowering of a curated stdlib subset onto capability ports.
        self.compat_imports = bool(compat_imports)

class CompileOrchestrator:
    def __init__(self):
        self.last_success_snapshot_id: Optional[str] = None
        
    def compile(self, request: CompileRequest) -> CompileSnapshot:
        snapshot_id = uuid.uuid4().hex
        stage_statuses = []
        diagnostics: List[DiagnosticItem] = []
        
        # 1. Compatibility Profile & Normalization
        profile = CompatibilityProfileRegistry.get_profile(request.profile_name)
        normalizer = SourceNormalizer(profile)
        normalized_code = normalizer.normalize(request.source_code)
        diagnostics.extend(self._normalization_diagnostics(normalizer))
        stage_statuses.append({"stage": "Normalization", "status": "SUCCESS"})
        
        # 2. Lexing & Parsing
        cursor = SourceCursor(normalized_code)
        lexer = Lexer(cursor, language_type=request.language_type.value)
        tokens = lexer.tokenize()
        
        parser = Parser(request.language_type)
        ast_node, parser_diagnostics = parser.parse(tokens)
        diagnostics.extend(self._parser_diagnostics(parser_diagnostics))
        stage_statuses.append({"stage": "Parsing", "status": "SUCCESS"})
        
        # 3. Semantic Recovery
        recovery_engine = NodeRecoveryEngine([])
        recovered_ast = recovery_engine.recover(ast_node)
        stage_statuses.append({"stage": "SemanticRecovery", "status": "SUCCESS"})
        
        # 4. IR Generation
        ir_projector = IRProjector(
            request.language_type,
            compatibility_profile=profile,
            runtime_mode=request.runtime_mode,
            compat_imports=request.compat_imports,
        )
        ir_node = None
        executable_artifacts = None
        render_artifacts = None
        if request.language_type == LanguageType.MCL:
            ir_node = ir_projector.project_render_ir(recovered_ast)
            compiler = MCLCompilerService()
            render_artifacts, compile_diags = compiler.compile(
                recovered_ast,
                request.contract_version,
                request.page_namespace or f"mcl-page-{snapshot_id[:8]}",
                compatibility_profile=profile,
            )
            diagnostics.extend(compile_diags)
            # 把 chart 样式（container_styles + chart_styles）与“用户已定义样式”标记合入浏览器端使用的 IR 树，
            # 否则 chart 的 chart-* 会丢失、SDK 默认样式也无法按需失效。
            if ir_node is not None and render_artifacts is not None:
                apply_chart_artifacts(
                    ir_node,
                    {item["node_id"]: item for item in render_artifacts.chart_components},
                )
                mark_user_styled_nodes(ir_node, set(render_artifacts.style.styled_node_ids))
        elif request.language_type == LanguageType.MCS:
            methods, skill_diags = ir_projector.project_execution_ir(recovered_ast)
            schedule_manifests = ir_projector.project_schedule_manifests(recovered_ast)
            diagnostics.extend(skill_diags)
            executable_artifacts = {
                "methods": methods,
                "schedule_manifests": schedule_manifests,
            }
        
        stage_statuses.append({"stage": "IRGeneration", "status": "SUCCESS"})
        
        status = self._resolve_status(diagnostics)
            
        if status == CompileStatus.SUCCESS:
            self.last_success_snapshot_id = snapshot_id
            
        return CompileSnapshot(
            snapshot_id=snapshot_id,
            request_id=request.request_id,
            overall_status=status,
            stage_statuses=stage_statuses,
            diagnostics=diagnostics,
            ast_node=recovered_ast,
            ir_node=ir_node,
            executable_artifacts=executable_artifacts,
            render_artifacts=render_artifacts,
            last_success_snapshot_id=self.last_success_snapshot_id,
            runtime_mode=request.runtime_mode,
        )

    def _normalization_diagnostics(self, normalizer: SourceNormalizer) -> List[DiagnosticItem]:
        diagnostics = []
        for action in normalizer.get_normalization_actions():
            diagnostics.append(
                DiagnosticItem(
                    diagnostic_id=action.action_id,
                    code="MCL-NORM-001",
                    severity=DiagnosticSeverity.INFORMATION,
                    message=f"已执行规范化: {action.action_type}",
                    stage=DiagnosticStage.NORMALIZATION,
                    source_range=SourceRange(start_line=1, start_col=0, end_line=1, end_col=0),
                )
            )
        return diagnostics

    def _parser_diagnostics(self, parser_diagnostics: List[str]) -> List[DiagnosticItem]:
        diagnostics = []
        for message in parser_diagnostics:
            diagnostics.append(
                DiagnosticItem(
                    diagnostic_id=uuid.uuid4().hex,
                    code="MCL-PARSE-001",
                    severity=DiagnosticSeverity.ERROR,
                    message=message,
                    stage=DiagnosticStage.PARSING,
                    source_range=SourceRange(start_line=1, start_col=0, end_line=1, end_col=0),
                )
            )
        return diagnostics

    def _resolve_status(self, diagnostics: List[DiagnosticItem]) -> CompileStatus:
        if any(item.severity == DiagnosticSeverity.ERROR for item in diagnostics):
            return CompileStatus.PARTIAL
        if any(item.severity == DiagnosticSeverity.WARNING for item in diagnostics):
            return CompileStatus.PARTIAL
        return CompileStatus.SUCCESS
