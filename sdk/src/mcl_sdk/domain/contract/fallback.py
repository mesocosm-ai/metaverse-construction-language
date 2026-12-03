from enum import Enum
from typing import List, Optional
from mcl_sdk.model import BaseModel

class FallbackStage(str, Enum):
    NORMALIZATION = "规范化"
    SEMANTIC_RECOVERY = "语义恢复"
    RENDER = "渲染"
    EXECUTION = "执行"
    SERVICE_CALL = "服务调用"

class FallbackCategory(str, Enum):
    STYLE_FALLBACK = "样式兜底"
    EMPTY_INFO_FALLBACK = "空信息兜底"
    TYPE_COERCION_FALLBACK = "字段转换兜底"
    EXPRESSION_FALLBACK = "表达式兜底"
    SERVICE_ERROR_FALLBACK = "服务错误兜底"
    RUNTIME_GUARANTEE = "运行时保底"

class FallbackImpactScope(str, Enum):
    FIELD_LEVEL = "字段级"
    COMPONENT_LEVEL = "组件级"
    PAGE_LEVEL = "页面级"
    METHOD_LEVEL = "方法级"
    SESSION_LEVEL = "会话级"

class FallbackRule(BaseModel):
    rule_id: str
    rule_name: str
    trigger_stage: FallbackStage
    allowed_conditions: List[str]
    forbidden_conditions: List[str]

class FallbackAction(BaseModel):
    action_id: str
    trigger_stage: FallbackStage
    trigger_reason: str
    fallback_category: FallbackCategory
    impact_scope: FallbackImpactScope
    fallback_summary: str
    is_visible_to_user: bool
