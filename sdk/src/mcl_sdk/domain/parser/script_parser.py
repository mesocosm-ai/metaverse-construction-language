import ast
import json
import re
from typing import Dict, Any, List, Optional
from mcl_sdk.model import BaseModel


class ScriptMethodAST(BaseModel):
    methodName: str
    metadata: Dict[str, Any] = {}
    flowCode: str


class ScriptScheduleAST(BaseModel):
    scheduleName: str
    metadata: Dict[str, Any] = {}


class ScriptPollAST(BaseModel):
    pollName: str
    metadata: Dict[str, Any] = {}


class ScriptAST(BaseModel):
    state: Dict[str, Any] = {}
    methods: Dict[str, ScriptMethodAST] = {}
    schedules: Dict[str, ScriptScheduleAST] = {}
    polls: Dict[str, ScriptPollAST] = {}



class ScriptBlockParser:
    def parse(self, code: str) -> ScriptAST:
        script_ast = ScriptAST()
        lines = code.split("\n")

        current_entity_type: Optional[str] = None
        current_entity_name: Optional[str] = None
        current_block: Optional[str] = None
        flow_buffer: List[str] = []
        mapping_buffer: List[str] = []

        def commit_block() -> None:
            nonlocal current_block, flow_buffer, mapping_buffer
            if not current_entity_name or not current_block:
                flow_buffer = []
                mapping_buffer = []
                current_block = None
                return

            entity = self._get_entity(script_ast, current_entity_type, current_entity_name)
            if entity is None:
                flow_buffer = []
                mapping_buffer = []
                current_block = None
                return

            if current_entity_type == "method":
                if current_block == "flow":
                    entity.flowCode = self._normalize_flow(flow_buffer)
                elif current_block in {"input", "return"}:
                    entity.metadata[current_block] = self._parse_contract_lines(mapping_buffer)
            else:
                if current_block != "desc":
                    entity.metadata[current_block] = self._parse_mapping_lines(mapping_buffer)

            flow_buffer = []
            mapping_buffer = []
            current_block = None

        def commit_entity() -> None:
            commit_block()

        for line in lines:
            stripped = line.strip()
            if not stripped:
                if current_block == "flow":
                    flow_buffer.append(line)
                continue

            m_entity = re.match(r"^(def|schedule|poll)\s+([a-zA-Z0-9_]+):", stripped)
            if m_entity:
                commit_entity()
                entity_type, entity_name = m_entity.groups()
                current_entity_type = {
                    "def": "method",
                    "schedule": "schedule",
                    "poll": "poll",
                }[entity_type]
                current_entity_name = entity_name
                if current_entity_type == "method":
                    script_ast.methods[current_entity_name] = ScriptMethodAST(
                        methodName=current_entity_name,
                        metadata={},
                        flowCode="pass",
                    )
                elif current_entity_type == "schedule":
                    script_ast.schedules[current_entity_name] = ScriptScheduleAST(
                        scheduleName=current_entity_name,
                        metadata={},
                    )
                else:
                    script_ast.polls[current_entity_name] = ScriptPollAST(
                        pollName=current_entity_name,
                        metadata={},
                    )
                continue

            if current_entity_name:
                m_tag = re.match(r"^@([a-zA-Z0-9_]+):(.*)$", stripped)
                if m_tag:
                    commit_block()
                    block_name = m_tag.group(1)
                    inline_value = m_tag.group(2).strip()
                    current_block = block_name
                    if inline_value:
                        entity = self._get_entity(script_ast, current_entity_type, current_entity_name)
                        if entity is not None:
                            entity.metadata[block_name] = self._parse_literal(inline_value)
                        current_block = None
                    continue

                if current_block == "flow":
                    flow_buffer.append(line)
                elif current_block in {"input", "return", "trigger", "invoke", "policy", "target", "interval"}:
                    mapping_buffer.append(line)

        commit_entity()
        script_ast.state = self._parse_state(lines)
        return script_ast

    def _parse_state(self, lines: List[str]) -> Dict[str, Any]:
        state: Dict[str, Any] = {}
        in_state = False
        base_indent = -1
        index = 0
        while index < len(lines):
            line = lines[index]
            stripped = line.strip()
            indent = len(line) - len(line.lstrip())
            if not stripped:
                index += 1
                continue
            if stripped == "state:":
                in_state = True
                base_indent = -1
                index += 1
                continue
            if not in_state:
                index += 1
                continue
            if re.match(r"^def\s+[a-zA-Z0-9_]+:", stripped):
                break
            if base_indent == -1:
                base_indent = indent
            if indent < base_indent:
                break
            if ":" not in stripped:
                index += 1
                continue
            key, raw_value = stripped.split(":", 1)
            normalized_key = self._normalize_state_key(key.strip())
            if not normalized_key:
                index += 1
                continue
            value_text = raw_value.strip()
            if value_text in {"{", "["}:
                value_text, index = self._collect_multiline_literal(lines, index, value_text)
            else:
                index += 1
            state[normalized_key] = self._parse_literal(value_text)
        return state

    def _collect_multiline_literal(
        self,
        lines: List[str],
        start_index: int,
        opening_token: str,
    ) -> tuple[str, int]:
        parts = [opening_token]
        bracket_depth = opening_token.count("{") + opening_token.count("[")
        bracket_depth -= opening_token.count("}") + opening_token.count("]")
        index = start_index + 1

        while index < len(lines):
            segment = lines[index].strip()
            if segment:
                parts.append(segment)
                bracket_depth += segment.count("{") + segment.count("[")
                bracket_depth -= segment.count("}") + segment.count("]")
                if bracket_depth <= 0:
                    index += 1
                    break
            index += 1

        return "\n".join(parts), index

    def _normalize_state_key(self, raw_key: str) -> str:
        key = str(raw_key or "").strip()
        if not key:
            return ""
        match = re.match(r"^([a-zA-Z0-9_]+)\((.*?)\)(?:<.*?>)?$", key)
        if match:
            return match.group(1)
        return key

    def _get_entity(
        self,
        script_ast: ScriptAST,
        entity_type: Optional[str],
        entity_name: Optional[str],
    ) -> Optional[BaseModel]:
        if not entity_type or not entity_name:
            return None
        if entity_type == "method":
            return script_ast.methods.get(entity_name)
        if entity_type == "schedule":
            return script_ast.schedules.get(entity_name)
        if entity_type == "poll":
            return script_ast.polls.get(entity_name)
        return None

    def _normalize_flow(self, flow_buffer: List[str]) -> str:
        while flow_buffer and not flow_buffer[0].strip():
            flow_buffer.pop(0)
        while flow_buffer and not flow_buffer[-1].strip():
            flow_buffer.pop()
        if not flow_buffer:
            return "pass"
        indents = [len(line) - len(line.lstrip()) for line in flow_buffer if line.strip()]
        base_indent = min(indents) if indents else 0
        cleaned_flow = []
        for line in flow_buffer:
            if not line.strip():
                cleaned_flow.append("")
                continue
            curr_indent = len(line) - len(line.lstrip())
            cleaned_flow.append(line[base_indent:] if curr_indent >= base_indent else line.lstrip())
        return "\n".join(cleaned_flow)

    def _parse_contract_lines(self, lines: List[str]) -> Dict[str, Any]:
        contract: Dict[str, Any] = {}
        for line in lines:
            stripped = line.strip()
            if not stripped:
                continue
            match = re.match(r"^([a-zA-Z0-9_]+)\((.*?)\)", stripped)
            if match:
                contract[match.group(1)] = {"type": match.group(2)}
        return contract

    def _parse_mapping_lines(self, lines: List[str]) -> Dict[str, Any]:
        root: Dict[str, Any] = {}
        normalized_lines = [line for line in lines if line.strip()]
        if not normalized_lines:
            return root

        base_indent = min(len(line) - len(line.lstrip()) for line in normalized_lines)
        stack: List[tuple[int, Dict[str, Any]]] = [(-1, root)]

        for line in normalized_lines:
            stripped = line.strip()
            if ":" not in stripped:
                continue
            indent = (len(line) - len(line.lstrip())) - base_indent
            key, raw_value = stripped.split(":", 1)
            while len(stack) > 1 and indent <= stack[-1][0]:
                stack.pop()
            parent = stack[-1][1]
            raw_value = raw_value.strip()
            if not raw_value:
                nested: Dict[str, Any] = {}
                parent[key.strip()] = nested
                stack.append((indent, nested))
                continue
            parent[key.strip()] = self._parse_literal(raw_value)
        return root

    def _parse_literal(self, raw_value: str) -> Any:
        if raw_value in ("true", "false", "null"):
            return {"true": True, "false": False, "null": None}[raw_value]
        if raw_value in ("True", "False", "None"):
            return {"True": True, "False": False, "None": None}[raw_value]
        if raw_value in ("[]", "{}"):
            return [] if raw_value == "[]" else {}
        if raw_value.startswith(("[", "{", "(", "'", '"')):
            try:
                return json.loads(raw_value)
            except (json.JSONDecodeError, TypeError):
                pass
            try:
                return ast.literal_eval(raw_value)
            except (SyntaxError, ValueError):
                pass
        if re.fullmatch(r"-?\d+", raw_value):
            return int(raw_value)
        if re.fullmatch(r"-?\d+\.\d+", raw_value):
            return float(raw_value)
        if raw_value.startswith(("'", '"')) and raw_value.endswith(("'", '"')):
            return raw_value[1:-1]
        return raw_value
