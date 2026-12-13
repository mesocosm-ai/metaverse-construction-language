from enum import Enum
from typing import Optional, Any, Dict
from mcl_sdk.model import BaseModel

class ErrorCategory(str, Enum):
    CONTRACT_ERROR = "契约错误"
    RUNTIME_ERROR = "运行错误"
    EXTERNAL_DEPENDENCY_ERROR = "外部依赖错误"
    PERMISSION_ERROR = "权限错误"
    TIMEOUT_ERROR = "超时错误"

class ServiceErrorObject(BaseModel):
    error_code: str
    error_category: ErrorCategory
    error_message: str
    is_retryable: bool
    suggested_action: str
    request_trace_id: str
    fallback_result: Optional[Any] = None
    # Structured diagnostics the renderer/tools may display without parsing
    # the message, e.g. ``{"traceback": [...]}`` or capability failure details.
    details: Optional[Dict[str, Any]] = None
