from datetime import datetime
from typing import Dict, Any, List, Optional
from mcl_sdk.model import BaseModel, Field
from ...domain.contract.schema import (
    LanguageType,
    ScheduleExecutionRecord,
    ScheduleManifest,
    ScheduleStatus,
    ScheduleTaskQueryItem,
)
from ...application.compiler.orchestrator import CompileOrchestrator, CompileRequest
from ...application.runtime.executor import MCSExecutionRuntime, ExecuteRequest, ExecuteResponse
from ...application.runtime.scheduler import ScheduleScanResult, ScheduleService
from ...infrastructure.repository.snapshot_repo import SnapshotRepository
from ...application.compiler.snapshot import CompileSnapshot
from ...domain.contract.fallback import FallbackAction
from ...domain.contract.diagnostics import DiagnosticItem
from ...domain.contract.error import ServiceErrorObject

class UnifiedCompileRequest(BaseModel):
    source_code: str
    language_type: LanguageType
    contract_version: str
    profile_name: str
    # ``legacy`` keeps the pre-v2 compile output; ``compat``/``strict`` also
    # project methods into the structured execution IR.
    runtime_mode: str = "legacy"

class UnifiedCompileResponse(BaseModel):
    request_id: str
    is_success: bool
    snapshot: Optional[CompileSnapshot] = None
    diagnostics: List[DiagnosticItem] = []
    fallback_actions: List[FallbackAction] = []

class UnifiedExecuteRequest(BaseModel):
    snapshot_id: str
    method_name: str
    input_params: Dict[str, Any]
    contract_version: str

class UnifiedExecuteResponse(BaseModel):
    is_success: bool
    return_data: Optional[Dict[str, Any]] = None
    structured_error: Optional[ServiceErrorObject] = None
    fallback_actions: List[FallbackAction] = []
    client_actions: List[Dict[str, Any]] = Field(default_factory=list)


class UnifiedScheduleRegisterRequest(BaseModel):
    snapshot_id: str
    space_id: str = "default"


class UnifiedScheduleCreateRequest(BaseModel):
    snapshot_id: str
    task_definition: ScheduleManifest
    # Callers that create a task on behalf of a user (for example a package
    # import) may ask for it to start paused. ``None`` keeps the historical
    # behaviour of creating an enabled task.
    initial_status: Optional[ScheduleStatus] = None


class UnifiedScheduleTaskActionRequest(BaseModel):
    task_id: str


class UnifiedScheduleTaskListRequest(BaseModel):
    space_id: Optional[str] = None
    status: Optional[ScheduleStatus] = None


class UnifiedScheduleExecutionRecordRequest(BaseModel):
    task_id: str
    limit: int = 100


class UnifiedScheduleScanRequest(BaseModel):
    current_time: Optional[str] = None


class UnifiedScheduleMutationResponse(BaseModel):
    is_success: bool
    task_definition: Optional[ScheduleManifest] = None
    execution_record: Optional[ScheduleExecutionRecord] = None
    structured_error: Optional[Dict[str, Any]] = None


class UnifiedScheduleListResponse(BaseModel):
    is_success: bool
    task_list: List[ScheduleTaskQueryItem] = []
    total_count: int = 0


class UnifiedScheduleExecutionRecordResponse(BaseModel):
    is_success: bool
    record_list: List[ScheduleExecutionRecord] = []
    total_count: int = 0


class UnifiedScheduleRegisterResponse(BaseModel):
    is_success: bool
    task_list: List[ScheduleManifest] = []
    total_count: int = 0


class UnifiedScheduleScanResponse(BaseModel):
    is_success: bool
    scan_result: Optional[ScheduleScanResult] = None


class GatewayService:
    def __init__(
        self,
        orchestrator: CompileOrchestrator,
        runtime: MCSExecutionRuntime,
        snapshot_repo: SnapshotRepository,
        schedule_service: Optional[ScheduleService] = None,
    ):
        self.orchestrator = orchestrator
        self.runtime = runtime
        self.snapshot_repo = snapshot_repo
        self.schedule_service = schedule_service or ScheduleService(runtime, snapshot_repo)
        
    def compile(self, req: UnifiedCompileRequest, persist: bool = True) -> UnifiedCompileResponse:
        internal_req = CompileRequest(
            source_code=req.source_code,
            language_type=req.language_type,
            contract_version=req.contract_version,
            profile_name=req.profile_name,
            target="default",
            runtime_mode=req.runtime_mode,
        )
        
        snapshot = self.orchestrator.compile(internal_req)
        
        # 保存快照以支持回退
        # ``persist=False`` 是无副作用预检：只返回诊断，不改动已发布快照，
        # 这样校验候选源码不会让 live 指针移动。
        if persist and snapshot.overall_status.value in ("success", "partial"):
            self.snapshot_repo.save(snapshot)
            
        return UnifiedCompileResponse(
            request_id=internal_req.request_id,
            is_success=(snapshot.overall_status.value in ("success", "partial")),
            snapshot=snapshot,
            diagnostics=snapshot.diagnostics,
            fallback_actions=[]
        )
        
    def execute(self, req: UnifiedExecuteRequest) -> UnifiedExecuteResponse:
        internal_req = ExecuteRequest(
            snapshot_id=req.snapshot_id,
            method_name=req.method_name,
            input_params=req.input_params,
            contract_version=req.contract_version
        )
        
        runtime_response = self.runtime.execute(
            internal_req.snapshot_id,
            internal_req.method_name,
            internal_req.input_params,
        )
        
        return UnifiedExecuteResponse(
            is_success=runtime_response.is_success,
            return_data=runtime_response.return_data,
            structured_error=runtime_response.structured_error,
            fallback_actions=runtime_response.fallback_actions,
            client_actions=runtime_response.client_actions,
        )

    def register_declared_schedules(
        self,
        req: UnifiedScheduleRegisterRequest,
    ) -> UnifiedScheduleRegisterResponse:
        task_list = self.schedule_service.register_declared_tasks(req.snapshot_id, req.space_id)
        return UnifiedScheduleRegisterResponse(
            is_success=True,
            task_list=task_list,
            total_count=len(task_list),
        )

    def create_schedule_task(
        self,
        req: UnifiedScheduleCreateRequest,
    ) -> UnifiedScheduleMutationResponse:
        task = self.schedule_service.create_runtime_task(
            req.snapshot_id,
            req.task_definition,
            initial_status=req.initial_status,
        )
        return UnifiedScheduleMutationResponse(is_success=True, task_definition=task)

    def update_schedule_task(
        self,
        req: UnifiedScheduleCreateRequest,
    ) -> UnifiedScheduleMutationResponse:
        task = self.schedule_service.update_task(req.task_definition)
        return self._task_response(task, "Task not found")

    def pause_schedule_task(
        self,
        req: UnifiedScheduleTaskActionRequest,
    ) -> UnifiedScheduleMutationResponse:
        task = self.schedule_service.pause_task(req.task_id)
        return self._task_response(task, "Task not found")

    def resume_schedule_task(
        self,
        req: UnifiedScheduleTaskActionRequest,
    ) -> UnifiedScheduleMutationResponse:
        task = self.schedule_service.resume_task(req.task_id)
        return self._task_response(task, "Task not found")

    def delete_schedule_task(
        self,
        req: UnifiedScheduleTaskActionRequest,
    ) -> UnifiedScheduleMutationResponse:
        task = self.schedule_service.delete_task(req.task_id)
        return self._task_response(task, "Task not found")

    def manual_trigger_schedule_task(
        self,
        req: UnifiedScheduleTaskActionRequest,
    ) -> UnifiedScheduleMutationResponse:
        record = self.schedule_service.manual_trigger(req.task_id)
        if not record:
            return UnifiedScheduleMutationResponse(
                is_success=False,
                structured_error={"message": "Task not found"},
            )
        return UnifiedScheduleMutationResponse(is_success=True, execution_record=record)

    def list_schedule_tasks(
        self,
        req: UnifiedScheduleTaskListRequest,
    ) -> UnifiedScheduleListResponse:
        task_list = self.schedule_service.list_tasks(req.space_id, req.status)
        return UnifiedScheduleListResponse(
            is_success=True,
            task_list=task_list,
            total_count=len(task_list),
        )

    def list_schedule_execution_records(
        self,
        req: UnifiedScheduleExecutionRecordRequest,
    ) -> UnifiedScheduleExecutionRecordResponse:
        record_list = self.schedule_service.list_records(req.task_id, req.limit)
        return UnifiedScheduleExecutionRecordResponse(
            is_success=True,
            record_list=record_list,
            total_count=len(record_list),
        )

    def scan_schedule_tasks(
        self,
        req: UnifiedScheduleScanRequest,
    ) -> UnifiedScheduleScanResponse:
        current_time = self._parse_time(req.current_time)
        return UnifiedScheduleScanResponse(
            is_success=True,
            scan_result=self.schedule_service.scan_due_tasks(current_time),
        )

    def _task_response(
        self,
        task: Optional[ScheduleManifest],
        not_found_message: str,
    ) -> UnifiedScheduleMutationResponse:
        if not task:
            return UnifiedScheduleMutationResponse(
                is_success=False,
                structured_error={"message": not_found_message},
            )
        return UnifiedScheduleMutationResponse(is_success=True, task_definition=task)

    def _parse_time(self, raw_value: Optional[str]) -> Optional[datetime]:
        if not raw_value:
            return None
        value = raw_value.replace("Z", "+00:00")
        return datetime.fromisoformat(value)
