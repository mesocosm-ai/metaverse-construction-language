from enum import Enum
from mcl_sdk.model import BaseModel

class RiskThreshold(str, Enum):
    LOW = "低"
    MEDIUM = "中"
    HIGH = "高"

class CompatibilityProfile(BaseModel):
    profile_name: str
    allow_trailing_comma: bool
    allow_single_quote: bool
    allow_implicit_type_conversion: bool
    allow_legacy_skill_args_list: bool = False
    auto_convert_legacy_skill_args_list: bool = False
    legacy_skill_args_diagnostic_level: str = "error"
    risk_threshold: RiskThreshold

class CompatibilityProfileRegistry:
    STRICT_MODE = CompatibilityProfile(
        profile_name="严格模式",
        allow_trailing_comma=False,
        allow_single_quote=False,
        allow_implicit_type_conversion=False,
        allow_legacy_skill_args_list=False,
        auto_convert_legacy_skill_args_list=False,
        legacy_skill_args_diagnostic_level="error",
        risk_threshold=RiskThreshold.LOW
    )
    
    LOOSE_MIGRATION_MODE = CompatibilityProfile(
        profile_name="宽松迁移模式",
        allow_trailing_comma=True,
        allow_single_quote=True,
        allow_implicit_type_conversion=True,
        allow_legacy_skill_args_list=True,
        auto_convert_legacy_skill_args_list=True,
        legacy_skill_args_diagnostic_level="warning",
        risk_threshold=RiskThreshold.MEDIUM
    )
    
    HISTORICAL_MODE = CompatibilityProfile(
        profile_name="历史兼容模式",
        allow_trailing_comma=True,
        allow_single_quote=True,
        allow_implicit_type_conversion=True,
        allow_legacy_skill_args_list=True,
        auto_convert_legacy_skill_args_list=True,
        legacy_skill_args_diagnostic_level="warning",
        risk_threshold=RiskThreshold.HIGH
    )
    
    @classmethod
    def get_profile(cls, name: str) -> CompatibilityProfile:
        profiles = {
            "严格模式": cls.STRICT_MODE,
            "strict": cls.STRICT_MODE,
            "skill-strict-v2": cls.STRICT_MODE,
            "宽松迁移模式": cls.LOOSE_MIGRATION_MODE,
            "compat": cls.LOOSE_MIGRATION_MODE,
            "skill-compat-v2": cls.LOOSE_MIGRATION_MODE,
            "历史兼容模式": cls.HISTORICAL_MODE,
            "migration-audit": cls.HISTORICAL_MODE,
        }
        return profiles.get(name, cls.LOOSE_MIGRATION_MODE)
