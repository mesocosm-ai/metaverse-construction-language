from enum import Enum
from typing import Optional, List
from mcl_sdk.model import BaseModel
from .schema import SourceRange

class DiagnosticSeverity(str, Enum):
    ERROR = "Error"
    WARNING = "Warning"
    INFORMATION = "Information"
    HINT = "Hint"

class DiagnosticStage(str, Enum):
    NORMALIZATION = "规范化"
    PARSING = "解析"
    SEMANTIC_RECOVERY = "语义恢复"
    SEMANTIC_ANALYSIS = "语义分析"
    COMPILATION = "编译"
    RUNTIME = "运行时"

class DiagnosticItem(BaseModel):
    diagnostic_id: str
    code: str
    severity: DiagnosticSeverity
    message: str
    stage: DiagnosticStage
    source_range: SourceRange
    repair_suggestion: Optional[str] = None
    triggers_fallback: bool = False
    associated_fallback_id: Optional[str] = None

class DiagnosticCatalog:
    """Diagnostic Code Dictionary"""
    CODES = {
        "MCL-SYN-001": {"severity": DiagnosticSeverity.ERROR, "message": "语法结构未闭合", "stage": DiagnosticStage.PARSING},
        "MCL-SEM-001": {"severity": DiagnosticSeverity.WARNING, "message": "发现宽松写法", "stage": DiagnosticStage.NORMALIZATION},
        "MCL-SEM-002": {"severity": DiagnosticSeverity.ERROR, "message": "数据类型不匹配且无法转换", "stage": DiagnosticStage.SEMANTIC_ANALYSIS},
        "MCS-SYN-001": {"severity": DiagnosticSeverity.ERROR, "message": "缺少必要的@tag定义", "stage": DiagnosticStage.PARSING},
    }
