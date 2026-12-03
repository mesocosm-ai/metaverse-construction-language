from mcl_sdk.model import BaseModel
from typing import List, Dict, Any
from .schema import LanguageType

class LanguageDefinition(BaseModel):
    extension: str
    responsibility: str
    artifacts: List[str]

class ContractSummary(BaseModel):
    hash: str
    version: str
    build_time: str
    change_type: str

class ContractPack(BaseModel):
    contract_version: str
    language_type: LanguageType
    ast_model_version: str
    ir_model_version: str
    compatibility_profiles: List[Dict[str, Any]]
    diagnostic_codes: List[Dict[str, Any]]
    rules: List[Dict[str, Any]]
    fallback_rules: List[Dict[str, Any]]
    summary: ContractSummary

class LanguageSpecRegistry:
    MCL_SPEC = LanguageDefinition(
        extension=".mcl",
        responsibility="声明界面结构、样式、状态、交互逻辑",
        artifacts=["视图AST", "样式AST", "脚本AST", "渲染IR"]
    )
    
    MCS_SPEC = LanguageDefinition(
        extension=".mcs",
        responsibility="声明服务方法、输入输出契约、逻辑流、执行约束",
        artifacts=["服务AST", "执行IR", "诊断结果", "可执行代码产物"]
    )
    
    @classmethod
    def get_spec(cls, lang_type: LanguageType) -> LanguageDefinition:
        if lang_type == LanguageType.MCL:
            return cls.MCL_SPEC
        return cls.MCS_SPEC
