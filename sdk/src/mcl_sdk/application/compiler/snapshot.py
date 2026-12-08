from enum import Enum
from typing import List, Dict, Any, Optional
from mcl_sdk.model import BaseModel
from ...domain.contract.schema import ASTNode, IRNode, MCLRenderArtifacts
from ...domain.contract.diagnostics import DiagnosticItem

class CompileStatus(str, Enum):
    SUCCESS = "success"
    PARTIAL = "partial"
    FAILED = "failed"
    CANCELLED = "cancelled"

class CompileSnapshot(BaseModel):
    snapshot_id: str
    request_id: str
    overall_status: CompileStatus
    stage_statuses: List[Dict[str, str]]
    diagnostics: List[DiagnosticItem]
    ast_node: Optional[ASTNode] = None
    ir_node: Optional[IRNode] = None
    executable_artifacts: Optional[Dict[str, Any]] = None
    render_artifacts: Optional[MCLRenderArtifacts] = None
    last_success_snapshot_id: Optional[str] = None
    runtime_mode: str = "legacy"
