import uuid
from typing import Dict, Any, List, Optional
from mcl_sdk.model import BaseModel
from ...domain.contract.schema import LanguageType
from ...application.compiler.snapshot import CompileSnapshot
from ...domain.contract.diagnostics import DiagnosticItem

class DiffItem(BaseModel):
    category: str  # e.g., 'ast', 'diagnostics', 'ir'
    path: str
    expected: Any
    actual: Any
    is_blocking: bool

class ConsistencyReport(BaseModel):
    report_id: str
    contract_version: str
    total_cases: int
    passed_cases: int
    allowed_diffs: int
    blocking_diffs: int
    diff_items: List[DiffItem] = []
    failure_reasons: List[str] = []
    is_release_allowed: bool

class DiffAnalyzer:
    def __init__(self):
        pass
        
    def compare_snapshots(self, expected: CompileSnapshot, actual: CompileSnapshot) -> List[DiffItem]:
        diffs = []
        # Compare status
        if expected.overall_status != actual.overall_status:
            diffs.append(DiffItem(
                category="status",
                path="overall_status",
                expected=expected.overall_status,
                actual=actual.overall_status,
                is_blocking=True
            ))
            
        # Compare diagnostics
        if len(expected.diagnostics) != len(actual.diagnostics):
            diffs.append(DiffItem(
                category="diagnostics",
                path="diagnostics_count",
                expected=len(expected.diagnostics),
                actual=len(actual.diagnostics),
                is_blocking=True
            ))
        else:
            for i, (exp_diag, act_diag) in enumerate(zip(expected.diagnostics, actual.diagnostics)):
                if exp_diag.code != act_diag.code:
                    diffs.append(DiffItem(
                        category="diagnostics",
                        path=f"diagnostics[{i}].code",
                        expected=exp_diag.code,
                        actual=act_diag.code,
                        is_blocking=True
                    ))
                    
        # Compare AST (simplified)
        if expected.ast_node and actual.ast_node:
            if expected.ast_node.node_type != actual.ast_node.node_type:
                diffs.append(DiffItem(
                    category="ast",
                    path="ast_node.node_type",
                    expected=expected.ast_node.node_type,
                    actual=actual.ast_node.node_type,
                    is_blocking=True
                ))
                
        return diffs
        
    def generate_report(self, contract_version: str, results: List[Dict[str, Any]]) -> ConsistencyReport:
        total_cases = len(results)
        passed_cases = 0
        allowed_diffs = 0
        blocking_diffs = 0
        all_diffs = []
        failure_reasons = []
        
        for res in results:
            diffs: List[DiffItem] = res.get("diffs", [])
            if not diffs:
                passed_cases += 1
            else:
                has_blocking = any(d.is_blocking for d in diffs)
                if has_blocking:
                    blocking_diffs += 1
                    all_diffs.extend([d for d in diffs if d.is_blocking])
                else:
                    allowed_diffs += 1
                    all_diffs.extend(diffs)
                    
        is_release_allowed = blocking_diffs == 0 and total_cases > 0
        
        if blocking_diffs > 0:
            failure_reasons.append(f"Found {blocking_diffs} cases with blocking differences.")
        if total_cases == 0:
            failure_reasons.append("No golden cases were executed.")
            
        return ConsistencyReport(
            report_id=str(uuid.uuid4()),
            contract_version=contract_version,
            total_cases=total_cases,
            passed_cases=passed_cases,
            allowed_diffs=allowed_diffs,
            blocking_diffs=blocking_diffs,
            diff_items=all_diffs,
            failure_reasons=failure_reasons,
            is_release_allowed=is_release_allowed
        )
