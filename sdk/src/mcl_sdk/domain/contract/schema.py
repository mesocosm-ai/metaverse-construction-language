from enum import Enum
from typing import List, Dict, Any, Optional
from mcl_sdk.model import BaseModel, Field, model_validator

class LanguageType(str, Enum):
    MCL = "MCL"
    MCS = "MCS"


class RuntimeMode(str, Enum):
    """How a Space is executed.

    ``strict``  runs only the structured interpreter: a method the interpreter
    cannot represent is a compile-time error and is refused at invoke time.
    ``compat``  runs the interpreter where it can and the legacy ``exec`` path
    otherwise; the compile step still reports every gap and each invoke reports
    which executor ran.  ``legacy`` keeps the pre-v2 flat dispatch and ``exec``.
    """

    STRICT = "strict"
    COMPAT = "compat"
    LEGACY = "legacy"

    @classmethod
    def parse(cls, raw: object, default: "RuntimeMode" = None) -> "RuntimeMode":
        value = str(raw or "").strip().lower()
        return {
            "strict": cls.STRICT,
            "v2": cls.STRICT,
            "v2-strict": cls.STRICT,
            "compat": cls.COMPAT,
            "hybrid": cls.COMPAT,
            "v2-compat": cls.COMPAT,
            "legacy": cls.LEGACY,
            "v1": cls.LEGACY,
        }.get(value, default or cls.COMPAT)


class ExecutionMode(str, Enum):
    STRUCTURED = "structured"
    LEGACY = "legacy"
    UNSUPPORTED = "unsupported"


class MethodNamespace(str, Enum):
    PAGE = "page"
    SERVICE = "service"


class ScheduleSourceType(str, Enum):
    DECLARED = "declared"
    RUNTIME = "runtime"


class ScheduleStatus(str, Enum):
    ENABLED = "enabled"
    PAUSED = "paused"
    DELETED = "deleted"
    COMPLETED = "completed"


class TriggerRuleType(str, Enum):
    ONCE = "once"
    INTERVAL = "interval"
    CRON = "cron"


class ScheduleConcurrencyPolicy(str, Enum):
    SKIP = "skip"
    REPLACE = "replace"
    ALLOW = "allow"


class ScheduleMisfirePolicy(str, Enum):
    IGNORE = "ignore"
    FIRE_ONCE = "once"
    RESCHEDULE = "reschedule"


class ScheduleExecutionTargetType(str, Enum):
    MCS_SERVICE_METHOD = "mcs_service_method"
    AGENT_SESSION = "agent_session"


class ScheduleExecutionStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCESS = "success"
    FAILED = "failed"
    SKIPPED = "skipped"


class PollOverlapPolicy(str, Enum):
    SKIP = "skip"
    ALLOW = "allow"


class PollStopCondition(str, Enum):
    MANUAL = "manual"
    PAGE_DESTROY = "page_destroy"
    MAX_FAILURES = "max_failures"
    TARGET_STATE = "target_state"


class PollRuntimeStatus(str, Enum):
    RUNNING = "running"
    PAUSED = "paused"
    STOPPED = "stopped"
    ERROR_STOPPED = "error_stopped"


class SourceRange(BaseModel):
    start_line: int
    start_col: int
    end_line: int
    end_col: int

class ASTNode(BaseModel):
    node_id: str
    node_type: str
    source_range: Optional[SourceRange] = None
    properties: Dict[str, Any] = Field(default_factory=dict)
    children: List['ASTNode'] = Field(default_factory=list)

class SemanticTag(str, Enum):
    COMPONENT = "COMPONENT"
    CONDITION = "CONDITION"
    LOOP = "LOOP"
    TEXT = "TEXT"
    EVENT = "EVENT"
    DATA_BINDING = "DATA_BINDING"

class IRNode(BaseModel):
    node_id: str
    node_type: str
    component_name: Optional[str] = None
    render_role: Optional[str] = None
    semantic_tags: List[SemanticTag] = Field(default_factory=list)
    attributes: Dict[str, Any] = Field(default_factory=dict)
    events: Dict[str, Any] = Field(default_factory=dict)
    children: List['IRNode'] = Field(default_factory=list)
    fallback_policies: List[str] = Field(default_factory=list)
    textContent: Optional[str] = None
    styles: Dict[str, str] = Field(default_factory=dict)
    extensions: Dict[str, Any] = Field(default_factory=dict)
    isBuiltIn: Optional[bool] = None
    fallback: Optional[bool] = None
    svgContent: Optional[str] = None

class ExecutionIRMethod(BaseModel):
    method_name: str
    input_contract: Dict[str, Any] = Field(default_factory=dict)
    return_contract: Dict[str, Any] = Field(default_factory=dict)
    flow_steps: List[Dict[str, Any]] = Field(default_factory=list)
    fallback_policies: List[str] = Field(default_factory=list)
    bridge_tags: List[str] = Field(default_factory=list)
    # Runtime V2: page and service methods live in separate namespaces, page
    # methods belong to exactly one route, and each method records which
    # executor may run it.  Defaults keep pre-v2 snapshots readable.
    namespace: str = MethodNamespace.SERVICE.value
    route: str = ""
    execution_mode: str = ExecutionMode.LEGACY.value
    structured_ir: Optional[Dict[str, Any]] = None
    unsupported_reasons: List[Dict[str, Any]] = Field(default_factory=list)
    # Host capability ports the method references (``http``, ``files``, ...).
    # Missing/disabled ports fail with CAPABILITY_UNAVAILABLE at invoke time.
    required_capabilities: List[str] = Field(default_factory=list)
    # Root names the method reads through `self.<name>` (excluding runtime
    # attributes).  A page -> service call only seeds these roots instead of
    # copying the whole page state per nested call.
    page_state_reads: List[str] = Field(default_factory=list)


class TriggerRuleManifest(BaseModel):
    trigger_type: TriggerRuleType
    run_at: Optional[str] = None
    interval_seconds: Optional[int] = None
    cron_expression: Optional[str] = None
    timezone: str = "UTC"


class ScheduleMCSTarget(BaseModel):
    snapshot_id: Optional[str] = None
    method_name: str
    args_template: Dict[str, Any] = Field(default_factory=dict)


class ScheduleExplicitSkill(BaseModel):
    skill_path: str
    skill_name: str
    activation_source: str = "slash_picker"
    order_index: int = 1


class ScheduleAgentTarget(BaseModel):
    agent_id: Optional[str] = None
    model_config_id: str
    user_prompt_template: str
    context_payload: Dict[str, Any] = Field(default_factory=dict)
    allow_human_handoff: bool = True
    explicit_skills: List[ScheduleExplicitSkill] = Field(default_factory=list)


class ScheduleManifest(BaseModel):
    task_id: str
    snapshot_id: Optional[str] = None
    space_id: str
    task_name: str
    description: str = ""
    source_type: ScheduleSourceType = ScheduleSourceType.DECLARED
    allow_manual_edit: bool = False
    status: ScheduleStatus = ScheduleStatus.ENABLED
    trigger: TriggerRuleManifest
    execution_target_type: ScheduleExecutionTargetType = (
        ScheduleExecutionTargetType.MCS_SERVICE_METHOD
    )
    mcs_target: Optional[ScheduleMCSTarget] = None
    agent_target: Optional[ScheduleAgentTarget] = None
    method_name: str = ""
    args_template: Dict[str, Any] = Field(default_factory=dict)
    concurrency_policy: ScheduleConcurrencyPolicy = ScheduleConcurrencyPolicy.SKIP
    misfire_policy: ScheduleMisfirePolicy = ScheduleMisfirePolicy.IGNORE
    max_retry_count: int = 0
    timeout_seconds: int = 60
    next_trigger_at: Optional[str] = None
    last_triggered_at: Optional[str] = None
    version: int = 1

    @model_validator(mode="after")
    def normalize_execution_target(self) -> "ScheduleManifest":
        if self.execution_target_type == ScheduleExecutionTargetType.AGENT_SESSION:
            if self.agent_target is None:
                raise ValueError("agent_target is required for agent_session schedules")
            self.method_name = ""
            self.args_template = {}
            self.mcs_target = None
            return self

        method_name = self.method_name.strip()
        if not method_name and self.mcs_target:
            method_name = self.mcs_target.method_name.strip()
        if not method_name:
            raise ValueError("method_name is required for mcs_service_method schedules")

        args_template = dict(self.args_template or {})
        if not args_template and self.mcs_target:
            args_template = dict(self.mcs_target.args_template or {})

        snapshot_id = self.snapshot_id
        if not snapshot_id and self.mcs_target:
            snapshot_id = self.mcs_target.snapshot_id

        self.method_name = method_name
        self.args_template = args_template
        self.snapshot_id = snapshot_id
        self.agent_target = None
        self.mcs_target = ScheduleMCSTarget(
            snapshot_id=snapshot_id,
            method_name=method_name,
            args_template=args_template,
        )
        return self


class ScheduleExecutionRecord(BaseModel):
    record_id: str
    task_id: str
    status: ScheduleExecutionStatus
    triggered_at: str
    started_at: Optional[str] = None
    finished_at: Optional[str] = None
    idempotency_key: str
    result_summary: Optional[Dict[str, Any]] = None
    structured_error: Optional[Dict[str, Any]] = None
    retry_count: int = 0


class ScheduleTaskQueryItem(BaseModel):
    task_id: str
    status: ScheduleStatus
    next_trigger_at: Optional[str] = None
    last_execution_status: str = "none"
    last_execution_at: Optional[str] = None
    last_error_summary: Optional[str] = None


class PollManifest(BaseModel):
    poll_name: str
    target_method: str
    description: str = ""
    interval_ms: int = 10000
    auto_start: bool = True
    pause_when_hidden: bool = True
    overlap_policy: PollOverlapPolicy = PollOverlapPolicy.SKIP
    max_failures: int = 3
    stop_condition: PollStopCondition = PollStopCondition.MANUAL
    stop_expression: Optional[str] = None


class ViewIRNode(BaseModel):
    node_id: str
    node_kind: str
    component_name: Optional[str] = None
    render_role: Optional[str] = None
    target_html_tag: Optional[str] = None
    static_attributes: Dict[str, Any] = Field(default_factory=dict)
    styles: Dict[str, Any] = Field(default_factory=dict)
    dynamic_slots: List[Dict[str, Any]] = Field(default_factory=list)
    event_definitions: List[Dict[str, Any]] = Field(default_factory=list)
    default_css_classes: List[str] = Field(default_factory=list)
    fallback_strategy: str = "render-universal-container"
    text_content: Optional[str] = None
    extensions: Dict[str, Any] = Field(default_factory=dict)
    children: List["ViewIRNode"] = Field(default_factory=list)


class HTMLStructureArtifact(BaseModel):
    root_container_tag: str = "div"
    template_text: str
    component_instance_plan: List[Dict[str, Any]] = Field(default_factory=list)
    anchor_list: List[Dict[str, Any]] = Field(default_factory=list)


class CSSStyleArtifact(BaseModel):
    page_namespace: str
    theme_variables: Dict[str, str] = Field(default_factory=dict)
    css_text: str
    rule_index_table: List[Dict[str, Any]] = Field(default_factory=list)
    priority_strategy: List[str] = Field(default_factory=list)
    chart_style_bindings: List[Dict[str, Any]] = Field(default_factory=list)
    styled_node_ids: List[str] = Field(default_factory=list)


class JSRuntimeArtifact(BaseModel):
    page_initial_state: Dict[str, Any] = Field(default_factory=dict)
    method_table: Dict[str, Dict[str, Any]] = Field(default_factory=dict)
    event_table: List[Dict[str, Any]] = Field(default_factory=list)
    binding_graph: List[Dict[str, Any]] = Field(default_factory=list)
    condition_block_plan: List[Dict[str, Any]] = Field(default_factory=list)
    loop_block_plan: List[Dict[str, Any]] = Field(default_factory=list)
    service_bridge_plan: List[Dict[str, Any]] = Field(default_factory=list)
    poll_plan: List[Dict[str, Any]] = Field(default_factory=list)


class MCLRenderArtifacts(BaseModel):
    contract_version: str
    view_ir_root: Optional[ViewIRNode] = None
    structure: HTMLStructureArtifact
    style: CSSStyleArtifact
    runtime: JSRuntimeArtifact
    chart_components: List[Dict[str, Any]] = Field(default_factory=list)
