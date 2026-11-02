import re
from typing import List, Dict, Any
from ...domain.contract.compatibility import CompatibilityProfile

class NormalizationAction:
    def __init__(self, action_id: str, action_type: str, old_content: str, new_content: str):
        self.action_id = action_id
        self.action_type = action_type
        self.old_content = old_content
        self.new_content = new_content

class SourceNormalizer:
    def __init__(self, profile: CompatibilityProfile):
        self.profile = profile
        self.actions = []
        self._action_counter = 0
        
    def _create_action_id(self) -> str:
        self._action_counter += 1
        return f"norm_act_{self._action_counter}"
        
    def normalize(self, source_code: str) -> str:
        normalized_code = source_code

        def is_control_block(content: str) -> bool:
            stripped = content.strip()
            return stripped.startswith("{when:") or stripped.startswith("{each:")
        
        if self.profile.allow_single_quote:
            # Replace single quotes with double quotes in JSON-like attribute blocks
            def replace_quotes(match):
                content = match.group(0)
                if is_control_block(content):
                    return content
                new_content = content.replace("'", '"')
                if content != new_content:
                    self.actions.append(
                        NormalizationAction(self._create_action_id(), "引号统一", content, new_content)
                    )
                return new_content
            normalized_code = re.sub(r'\{[^{}]*\}', replace_quotes, normalized_code)
                
        if self.profile.allow_trailing_comma:
            # Remove trailing commas in JSON-like attribute blocks
            def remove_trailing_comma(match):
                content = match.group(0)
                if is_control_block(content):
                    return content
                new_content = re.sub(r',\s*\}', '}', content)
                if content != new_content:
                    self.actions.append(
                        NormalizationAction(self._create_action_id(), "尾逗号修复", content, new_content)
                    )
                return new_content
            normalized_code = re.sub(r'\{[^{}]*\}', remove_trailing_comma, normalized_code)

        if self.profile.allow_implicit_type_conversion:
            # Fix unquoted keys in JSON blocks (common AI mistake)
            def fix_unquoted_keys(match):
                content = match.group(0)
                if is_control_block(content):
                    return content
                # Match unquoted keys before a colon, e.g. id: "foo" -> "id": "foo"
                new_content = re.sub(r'([{,]\s*)([a-zA-Z0-9_]+)\s*:', r'\1"\2":', content)
                if content != new_content:
                    self.actions.append(
                        NormalizationAction(self._create_action_id(), "无引号键修复", content, new_content)
                    )
                return new_content
            normalized_code = re.sub(r'\{[^{}]*\}', fix_unquoted_keys, normalized_code)

            # Fix True/False to true/false in JSON blocks
            def fix_booleans(match):
                content = match.group(0)
                if is_control_block(content):
                    return content
                new_content = re.sub(r':\s*True\b', r': true', content)
                new_content = re.sub(r':\s*False\b', r': false', new_content)
                new_content = re.sub(r':\s*None\b', r': null', new_content)
                if content != new_content:
                    self.actions.append(
                        NormalizationAction(self._create_action_id(), "布尔与空值字面量统一", content, new_content)
                    )
                return new_content
            normalized_code = re.sub(r'\{[^{}]*\}', fix_booleans, normalized_code)

            # Fix unquoted expressions starting with $ (e.g. $self.var or $var)
            def fix_unquoted_expressions(match):
                content = match.group(0)
                if is_control_block(content):
                    return content
                # Match unquoted values starting with $ and wrap them in "{{...}}"
                new_content = re.sub(r':\s*(\$[a-zA-Z0-9_\.]+)', r': "{{\1}}"', content)
                if content != new_content:
                    self.actions.append(
                        NormalizationAction(self._create_action_id(), "无引号表达式修复", content, new_content)
                    )
                return new_content
            normalized_code = re.sub(r'\{[^{}]*\}', fix_unquoted_expressions, normalized_code)
            
        return normalized_code
        
    def get_normalization_actions(self) -> List[NormalizationAction]:
        return self.actions
