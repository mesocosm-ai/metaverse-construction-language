import ast
import os
import re
from pathlib import Path, PurePosixPath
from typing import Any, Dict, List, Optional, Set

from mcl_sdk.model import BaseModel, ConfigDict, Field, model_validator

from .compatibility import CompatibilityProfile


SKILL_RESERVED_METHOD_NAMES: Set[str] = {
    "execute_skill",
    "call_mcp",
    "call",
    "get_state",
    "trigger_agent_session",
    "agent_session_state",
}
AGENT_SESSION_MODES: Set[str] = {"return_content", "initiate_only"}
AGENT_SESSION_PARAMETERS: Set[str] = {"user_prompt", "session_id", "mode", "model_id"}
AGENT_SESSION_STATE_PARAMETERS: Set[str] = {"session_id"}
SKILL_METHOD_NAME_PATTERN = re.compile(r"^[A-Za-z_]\w*$")


class SkillFlowDiagnostic(BaseModel):
    code: str
    severity: str
    message: str


class SkillFlowAnalysis(BaseModel):
    normalized_code: str
    diagnostics: List[SkillFlowDiagnostic] = Field(default_factory=list)
    bridge_tags: List[str] = Field(default_factory=list)


class SkillInvocationPayload(BaseModel):
    skill_path: str
    script_path: str
    method_name: str
    args: Dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_payload(self) -> "SkillInvocationPayload":
        self.skill_path = normalize_relative_path(self.skill_path, "skill_path")
        self.script_path = normalize_relative_path(self.script_path, "script_path")
        self.method_name = validate_skill_method_name(self.method_name)
        self.args = normalize_runtime_skill_args(self.args)
        return self


class SkillExecutionResult(BaseModel):
    stdout: str = ""
    stderr: str = ""
    exit_code: int = 0
    trace_id: Optional[str] = None
    client_actions: List[Dict[str, Any]] = Field(default_factory=list)


class AgentSessionInvocationPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_prompt: str
    mode: str
    session_id: str = ""
    model_id: str = ""


def agent_session_result(
    *,
    success: bool,
    mode: str = "",
    session_id: str = "",
    model_id: str = "",
    is_new_session: bool = False,
    assistant_message: str = "",
    error_code: str = "",
    error_message: str = "",
) -> Dict[str, Any]:
    """Return the fixed trigger_agent_session object. Failures never carry an id."""
    if not success:
        session_id = ""
        model_id = ""
        is_new_session = False
        assistant_message = ""
    return {
        "success": bool(success),
        "mode": mode if mode in AGENT_SESSION_MODES else "",
        "session_id": session_id,
        "model_id": model_id,
        "is_new_session": bool(is_new_session),
        "assistant_message": assistant_message,
        "error_code": "" if success else error_code,
        "error_message": "" if success else error_message,
    }


def parse_agent_session_call(
    raw: Dict[str, Any],
) -> tuple[Optional[AgentSessionInvocationPayload], Optional[Dict[str, Any]]]:
    """Validate a keyword call. Semantic emptiness is checked by the host."""
    if not isinstance(raw, dict):
        return None, agent_session_result(
            success=False,
            error_code="agent_unavailable",
            error_message="trigger_agent_session accepts keyword arguments only",
        )
    unknown = sorted(key for key in raw if key not in AGENT_SESSION_PARAMETERS)
    if unknown:
        return None, agent_session_result(
            success=False,
            error_code="agent_unavailable",
            error_message=f"trigger_agent_session does not support parameter {unknown[0]}",
        )
    mode_raw = raw.get("mode")
    mode = mode_raw.strip() if isinstance(mode_raw, str) else ""
    if mode not in AGENT_SESSION_MODES:
        return None, agent_session_result(
            success=False,
            mode=mode,
            error_code="invalid_mode",
            error_message="mode must be either return_content or initiate_only",
        )
    prompt_raw = raw.get("user_prompt")
    if not isinstance(prompt_raw, str):
        return None, agent_session_result(
            success=False,
            mode=mode,
            error_code="empty_user_prompt",
            error_message="user_prompt must be a string",
        )
    session_raw = raw.get("session_id", "")
    if session_raw is None:
        session_id = ""
    elif isinstance(session_raw, str):
        session_id = session_raw.strip()
    else:
        return None, agent_session_result(
            success=False,
            mode=mode,
            error_code="agent_unavailable",
            error_message="session_id must be a string",
        )
    model_raw = raw.get("model_id", "")
    if model_raw is None:
        model_id = ""
    elif isinstance(model_raw, str):
        model_id = model_raw.strip()
    else:
        return None, agent_session_result(
            success=False,
            mode=mode,
            error_code="agent_unavailable",
            error_message="model_id must be a string",
        )
    return AgentSessionInvocationPayload(
        user_prompt=prompt_raw,
        mode=mode,
        session_id=session_id,
        model_id=model_id,
    ), None


class McpInvocationPayload(BaseModel):
    server_name: str
    tool_name: str
    arguments: Dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_payload(self) -> "McpInvocationPayload":
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", self.server_name or ""):
            raise ValueError("MCP server_name 格式非法")
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]*", self.tool_name or ""):
            raise ValueError("MCP tool_name 格式非法")
        if not isinstance(self.arguments, dict):
            raise ValueError("MCP arguments 必须为 JSON 对象")
        return self


def is_reserved_skill_method_name(method_name: str) -> bool:
    return method_name in SKILL_RESERVED_METHOD_NAMES


def validate_skill_method_name(method_name: str) -> str:
    value = str(method_name or "").strip()
    if not value:
        raise ValueError("技能方法名称缺失")
    if not SKILL_METHOD_NAME_PATTERN.fullmatch(value):
        raise ValueError("技能方法名称格式非法")
    if is_reserved_skill_method_name(value):
        raise ValueError("保留方法名冲突")
    return value


def normalize_runtime_skill_args(args: Any) -> Dict[str, Any]:
    if args is None:
        return {}
    if isinstance(args, dict):
        return dict(args)
    raise ValueError("Skill 参数必须为 JSON 对象")


def normalize_relative_path(raw_path: str, field_name: str) -> str:
    value = str(raw_path or "").strip().replace("\\", "/")
    if not value:
        raise ValueError(f"{field_name} 不能为空")
    if value.startswith("/") or re.match(r"^[A-Za-z]:", value):
        raise ValueError(f"{field_name} 必须是相对路径")
    pure_path = PurePosixPath(value)
    if any(part in {"", ".", ".."} for part in pure_path.parts):
        raise ValueError(f"{field_name} 包含非法路径片段")
    return pure_path.as_posix()


def validate_skill_dir_name(dir_name: str) -> str:
    value = str(dir_name or "").strip()
    if not value:
        raise ValueError("技能目录名不能为空")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", value):
        raise ValueError("技能目录名非法")
    return value


# Skill 命名：kebab-case（小写、连字符分隔、无连续/首尾连字符）。
SKILL_NAME_PATTERN = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


def validate_skill_name(name: str) -> str:
    value = str(name or "").strip()
    if not value:
        raise ValueError("Skill 名不能为空")
    if not SKILL_NAME_PATTERN.fullmatch(value):
        raise ValueError("Skill 名必须为 kebab-case（小写字母/数字，连字符分隔）")
    return value


def to_skill_name(dir_name: str) -> str:
    """把目录名规范化为 kebab-case skill 名。

    仅做确定性改写（小写、下划线→连字符、折叠连续连字符、去首尾连字符），
    因此 ``dir_name`` 与 skill 名一一对应，无需目录重命名。
    """
    value = str(dir_name or "").strip().lower()
    value = value.replace("_", "-")
    value = re.sub(r"-+", "-", value)
    value = value.strip("-")
    return value


def _yaml_scalar(value: str) -> str:
    import json
    return json.dumps(value, ensure_ascii=False)


def build_skill_markdown(
    name: str,
    description: str,
    body: str = "",
    *,
    when_to_use: str | None = None,
    disable_model_invocation: bool | None = None,
) -> str:
    """生成带 YAML frontmatter 的 SKILL.md。"""
    lines = ["---", f"name: {validate_skill_name(name)}"]
    if description:
        lines.append(f"description: {_yaml_scalar(description)}")
    if when_to_use:
        lines.append(f"whenToUse: {_yaml_scalar(when_to_use)}")
    if disable_model_invocation is not None:
        lines.append(f"disable-model-invocation: {'true' if disable_model_invocation else 'false'}")
    lines.append("---")
    if body:
        lines.append("")
        lines.append(body)
    return "\n".join(lines) + "\n"


def strip_skill_frontmatter(content: str) -> str:
    """去掉 SKILL.md 开头的 YAML frontmatter（若有），返回正文。"""
    text = content or ""
    if not text.startswith("---"):
        return text
    lines = text.splitlines()
    if len(lines) < 2:
        return text
    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            return "\n".join(lines[index + 1:]).lstrip("\n")
    return text


def safe_upload_filename(filename: str) -> str:
    name = os.path.basename(str(filename or "").replace("\\", "/")).strip()
    if not name:
        raise ValueError("上传文件名不能为空")
    clean = re.sub(r"[^A-Za-z0-9._-]", "_", name)
    if clean in {"", ".", ".."}:
        raise ValueError("上传文件名非法")
    return clean


def resolve_path_within_root(root_dir: str, relative_path: str) -> str:
    normalized_path = normalize_relative_path(relative_path, "path")
    root = Path(root_dir).resolve()
    candidate = (root / normalized_path).resolve()
    try:
        candidate.relative_to(root)
    except ValueError as exc:
        raise ValueError("路径非法") from exc
    return str(candidate)


def analyze_skill_flow(
    flow_code: str,
    profile: CompatibilityProfile,
    dialect: str,
) -> SkillFlowAnalysis:
    wrapper = "async def __skill_flow__():\n"
    indented = "\n".join(f"    {line}" for line in (flow_code or "pass").splitlines()) or "    pass"
    try:
        module = ast.parse(wrapper + indented)
    except SyntaxError:
        return SkillFlowAnalysis(normalized_code=flow_code or "pass")

    transformer = _SkillFlowTransformer(profile, dialect)
    module = transformer.visit(module)
    ast.fix_missing_locations(module)
    body = module.body[0].body if module.body else []
    normalized = "\n".join(ast.unparse(node) for node in body) or "pass"
    return SkillFlowAnalysis(
        normalized_code=normalized,
        diagnostics=transformer.diagnostics,
        bridge_tags=sorted(transformer.bridge_tags),
    )


class _SkillFlowTransformer(ast.NodeTransformer):
    def __init__(self, profile: CompatibilityProfile, dialect: str):
        self.profile = profile
        self.dialect = dialect
        self.diagnostics: List[SkillFlowDiagnostic] = []
        self.bridge_tags: Set[str] = set()

    def visit_Call(self, node: ast.Call) -> ast.AST:
        self.generic_visit(node)
        bridge_tag = self._get_bridge_tag(node.func)
        if not bridge_tag:
            return node
        self.bridge_tags.add(bridge_tag)
        keywords = {item.arg: item for item in node.keywords if item.arg}
        if bridge_tag.endswith("trigger_agent_session"):
            self._validate_agent_session_call(node, keywords)
        elif bridge_tag.endswith("agent_session_state"):
            self._validate_agent_session_state_call(node, keywords)
        elif bridge_tag.endswith("call_mcp"):
            self._validate_mcp_call(keywords)
        else:
            self._validate_method_name(keywords)
            self._normalize_args_keyword(node, keywords)
        return node

    def _get_bridge_tag(self, func: ast.AST) -> Optional[str]:
        if not isinstance(func, ast.Attribute):
            return None
        if isinstance(func.value, ast.Name) and func.value.id == "self" and func.attr == "execute_skill":
            return "builtin:self.execute_skill"
        if isinstance(func.value, ast.Name) and func.value.id == "mcs" and func.attr == "execute_skill":
            return "builtin:mcs.execute_skill"
        if isinstance(func.value, ast.Name) and func.value.id == "self" and func.attr == "call_mcp":
            return "builtin:self.call_mcp"
        if isinstance(func.value, ast.Name) and func.value.id == "mcs" and func.attr == "call_mcp":
            return "builtin:mcs.call_mcp"
        if isinstance(func.value, ast.Name) and func.value.id == "self" and func.attr == "trigger_agent_session":
            return "builtin:self.trigger_agent_session"
        if isinstance(func.value, ast.Name) and func.value.id == "mcs" and func.attr == "trigger_agent_session":
            return "builtin:mcs.trigger_agent_session"
        if isinstance(func.value, ast.Name) and func.value.id == "self" and func.attr == "agent_session_state":
            return "builtin:self.agent_session_state"
        if isinstance(func.value, ast.Name) and func.value.id == "mcs" and func.attr == "agent_session_state":
            return "builtin:mcs.agent_session_state"
        return None

    def _validate_agent_session_call(self, node: ast.Call, keywords: Dict[str, ast.keyword]) -> None:
        if node.args or any(item.arg is None for item in node.keywords):
            self._append_agent("001", "Error", "trigger_agent_session 只允许关键字参数")
        for name in keywords:
            if name not in AGENT_SESSION_PARAMETERS:
                self._append_agent("004", "Error", f"trigger_agent_session 不支持参数 {name}")
        if "user_prompt" not in keywords:
            self._append_agent("002", "Error", "trigger_agent_session 缺少 user_prompt")
        mode_keyword = keywords.get("mode")
        if mode_keyword is None:
            self._append_agent("003", "Error", "trigger_agent_session 缺少 mode")
            return
        if isinstance(mode_keyword.value, ast.Constant):
            mode_value = mode_keyword.value.value
            if mode_value not in AGENT_SESSION_MODES:
                self._append_agent("003", "Error", "trigger_agent_session 的 mode 只允许 return_content 或 initiate_only")

    def _validate_agent_session_state_call(self, node: ast.Call, keywords: Dict[str, ast.keyword]) -> None:
        if node.args or any(item.arg is None for item in node.keywords):
            self._append_agent("011", "Error", "agent_session_state 只允许关键字参数")
        for name in keywords:
            if name not in AGENT_SESSION_STATE_PARAMETERS:
                self._append_agent("012", "Error", f"agent_session_state 不支持参数 {name}")
        if "session_id" not in keywords:
            self._append_agent("013", "Error", "agent_session_state 缺少 session_id")

    def _validate_mcp_call(self, keywords: Dict[str, ast.keyword]) -> None:
        for name, pattern in (
            ("server_name", r"[A-Za-z0-9_-]{1,32}"),
            ("tool_name", r"[A-Za-z_][A-Za-z0-9_.-]*"),
        ):
            keyword = keywords.get(name)
            if keyword is None:
                self._append("101", "Error", f"MCP {name} 缺失")
            elif isinstance(keyword.value, ast.Constant):
                value = keyword.value.value
                if not isinstance(value, str) or not re.fullmatch(pattern, value):
                    self._append("102", "Error", f"MCP {name} 格式非法")
        arguments = keywords.get("arguments")
        if arguments is None:
            self._append("103", "Error", "MCP arguments 缺失")
        elif isinstance(arguments.value, (ast.Constant, ast.List, ast.Tuple, ast.Set)):
            self._append("104", "Error", "MCP arguments 必须为对象")

    def _validate_method_name(self, keywords: Dict[str, ast.keyword]) -> None:
        keyword = keywords.get("method_name")
        if keyword is None:
            self._append("001", "Error", "技能方法名称缺失")
            return
        if isinstance(keyword.value, ast.Constant) and isinstance(keyword.value.value, str):
            try:
                validate_skill_method_name(keyword.value.value)
            except ValueError as exc:
                code = "005" if "保留方法名冲突" in str(exc) else "001"
                self._append(code, "Error", str(exc))

    def _normalize_args_keyword(
        self,
        node: ast.Call,
        keywords: Dict[str, ast.keyword],
    ) -> None:
        keyword = keywords.get("args")
        if keyword is None or (
            isinstance(keyword.value, ast.Constant) and keyword.value.value is None
        ):
            node.keywords = [item for item in node.keywords if item.arg != "args"]
            node.keywords.append(ast.keyword(arg="args", value=ast.Dict(keys=[], values=[])))
            return
        if isinstance(keyword.value, ast.Dict):
            return
        if isinstance(keyword.value, (ast.List, ast.Tuple)):
            payload = self._convert_legacy_args(keyword.value)
            if payload is None:
                return
            keyword.value = payload
            return
        if isinstance(keyword.value, (ast.Constant, ast.Set)):
            # Static non-object literals are definitely invalid; dynamic expressions
            # like `args` or `args or {}` should be validated at runtime instead.
            self._append("002", "Error", "Skill 参数必须为 JSON 对象")
            return
        return

    def _convert_legacy_args(self, node: ast.AST) -> Optional[ast.Dict]:
        if not self.profile.allow_legacy_skill_args_list:
            self._append("002", "Error", "Skill 参数必须为 JSON 对象")
            return None
        items = list(node.elts if isinstance(node, (ast.List, ast.Tuple)) else [])
        if len(items) % 2 != 0:
            self._append("004", "Error", "旧列表参数无法自动转换")
            return None
        keys: List[ast.Constant] = []
        values: List[ast.AST] = []
        used: Set[str] = set()
        for index in range(0, len(items), 2):
            key_node = items[index]
            if not isinstance(key_node, ast.Constant) or not isinstance(key_node.value, str):
                self._append("004", "Error", "旧列表参数无法自动转换")
                return None
            if key_node.value in used:
                self._append("004", "Error", "旧列表参数无法自动转换")
                return None
            used.add(key_node.value)
            keys.append(ast.Constant(value=key_node.value))
            values.append(items[index + 1])
        self._append("003", "Warning", "检测到旧列表参数写法，已自动转换为对象")
        return ast.Dict(keys=keys, values=values)

    def _append(self, suffix: str, severity: str, message: str) -> None:
        self._append_code("SKILL", suffix, severity, message)

    def _append_agent(self, suffix: str, severity: str, message: str) -> None:
        self._append_code("AGENT", suffix, severity, message)

    def _append_code(self, family: str, suffix: str, severity: str, message: str) -> None:
        self.diagnostics.append(
            SkillFlowDiagnostic(
                code=f"{self.dialect}-{family}-{suffix}",
                severity=severity,
                message=message,
            )
        )

def agent_session_state_result(
    *,
    success: bool,
    session_id: str = "",
    status: str = "unknown",
    assistant_message: str = "",
    error_code: str = "",
    error_message: str = "",
) -> Dict[str, Any]:
    """Return the fixed agent_session_state object. Failures never carry content."""
    if not success:
        return {
            "success": False,
            "session_id": session_id,
            "status": "unknown",
            "assistant_message": "",
            "error_code": error_code,
            "error_message": error_message,
        }
    return {
        "success": True,
        "session_id": session_id,
        "status": status if status in {"running", "idle", "unknown"} else "unknown",
        "assistant_message": assistant_message,
        "error_code": "",
        "error_message": "",
    }


def parse_agent_session_state_call(
    raw: Dict[str, Any],
) -> tuple[Optional[str], Optional[Dict[str, Any]]]:
    """Validate a keyword call for agent_session_state."""
    if not isinstance(raw, dict):
        return None, agent_session_state_result(
            success=False,
            error_code="agent_unavailable",
            error_message="agent_session_state accepts keyword arguments only",
        )
    # The structured interpreter dispatches ``self.<builtin>(...)`` through the
    # method-call convention, which binds the keywords into one ``args`` dict.
    if set(raw) == {"args"} and isinstance(raw.get("args"), dict):
        raw = raw["args"]
    unknown = sorted(key for key in raw if key not in AGENT_SESSION_STATE_PARAMETERS)
    if unknown:
        return None, agent_session_state_result(
            success=False,
            error_code="agent_unavailable",
            error_message=f"agent_session_state does not support parameter {unknown[0]}",
        )
    session_raw = raw.get("session_id", "")
    if not isinstance(session_raw, str) or session_raw.strip() == "":
        return None, agent_session_state_result(
            success=False,
            error_code="invalid_session_id",
            error_message="session_id must be a non-empty string",
        )
    return session_raw.strip(), None
