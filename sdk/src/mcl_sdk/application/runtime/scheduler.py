import copy
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional, Protocol

from mcl_sdk.model import BaseModel

from ...domain.contract.cron_expression import cron_expression_error
from ...domain.contract.schema import (
    ScheduleConcurrencyPolicy,
    ScheduleExecutionTargetType,
    ScheduleExecutionRecord,
    ScheduleExecutionStatus,
    ScheduleManifest,
    ScheduleMisfirePolicy,
    ScheduleSourceType,
    ScheduleStatus,
    ScheduleTaskQueryItem,
    TriggerRuleManifest,
    TriggerRuleType,
)
from ...infrastructure.repository.schedule_repo import ScheduleRepository
from ...infrastructure.repository.snapshot_repo import SnapshotRepository
from .executor import MCSExecutionRuntime


class ScheduleScanResult(BaseModel):
    batch_id: str
    scan_time: str
    matched_task_count: int
    triggered_task_count: int
    skipped_task_count: int


class ScheduleExecutionOutcome(BaseModel):
    is_success: bool
    result_summary: Optional[Dict[str, Any]] = None
    structured_error: Optional[Dict[str, Any]] = None


class ScheduleExecutionHandler(Protocol):
    def execute(self, task: ScheduleManifest, triggered_at: datetime) -> ScheduleExecutionOutcome:
        ...


class ScheduleService:
    def __init__(
        self,
        runtime: MCSExecutionRuntime,
        snapshot_repo: SnapshotRepository,
        schedule_repo: Optional[ScheduleRepository] = None,
        execution_handler: Optional[ScheduleExecutionHandler] = None,
        mcs_execution_handler: Optional[
            Callable[[ScheduleManifest, datetime], ScheduleExecutionOutcome]
        ] = None,
    ) -> None:
        self.runtime = runtime
        self.snapshot_repo = snapshot_repo
        self.schedule_repo = schedule_repo or ScheduleRepository()
        self.execution_handler = execution_handler
        self.mcs_execution_handler = mcs_execution_handler
        self._running_task_ids: set[str] = set()

    def register_declared_tasks(self, snapshot_id: str, space_id: str = "default") -> List[ScheduleManifest]:
        snapshot = self.snapshot_repo.get(snapshot_id)
        manifests = snapshot.executable_artifacts.get("schedule_manifests", []) if snapshot else []
        saved = []
        for manifest in manifests:
            task = copy.deepcopy(manifest)
            task.snapshot_id = snapshot_id
            task.space_id = space_id or task.space_id
            saved.append(self.schedule_repo.save_task(task))
        current_ids = {task.task_id for task in saved}
        for task in self.schedule_repo.list_tasks(space_id):
            if task.source_type != ScheduleSourceType.DECLARED:
                continue
            if task.task_id in current_ids:
                continue
            self.schedule_repo.delete_task(task.task_id)
        return saved

    def create_runtime_task(
        self,
        snapshot_id: str,
        task: ScheduleManifest,
        initial_status: Optional[ScheduleStatus] = None,
    ) -> ScheduleManifest:
        runtime_task = copy.deepcopy(task)
        if runtime_task.execution_target_type == ScheduleExecutionTargetType.MCS_SERVICE_METHOD:
            runtime_task.snapshot_id = snapshot_id
        runtime_task.allow_manual_edit = True
        runtime_task.source_type = ScheduleSourceType.RUNTIME
        runtime_task.status = initial_status or ScheduleStatus.ENABLED
        if runtime_task.status != ScheduleStatus.ENABLED:
            # A paused task must not become due: the scanner only fires tasks
            # whose status is ENABLED and whose next_trigger_at has passed.
            runtime_task.next_trigger_at = None
        runtime_task.version += 1
        return self.schedule_repo.save_task(runtime_task)

    def update_task(self, task: ScheduleManifest) -> Optional[ScheduleManifest]:
        current_task = self.schedule_repo.get_task(task.task_id)
        if not current_task:
            return None
        updated_task = copy.deepcopy(task)
        updated_task.version = max(updated_task.version, current_task.version + 1)
        return self.schedule_repo.save_task(updated_task)

    def list_tasks(
        self,
        space_id: Optional[str] = None,
        status: Optional[ScheduleStatus] = None,
    ) -> List[ScheduleTaskQueryItem]:
        return [self._build_task_query_item(task) for task in self.schedule_repo.list_tasks(space_id, status)]

    def list_records(self, task_id: str, limit: int = 100) -> List[ScheduleExecutionRecord]:
        return self.schedule_repo.list_records(task_id, limit)

    def pause_task(self, task_id: str) -> Optional[ScheduleManifest]:
        return self._set_task_status(task_id, ScheduleStatus.PAUSED)

    def resume_task(self, task_id: str) -> Optional[ScheduleManifest]:
        return self._set_task_status(task_id, ScheduleStatus.ENABLED)

    def delete_task(self, task_id: str) -> Optional[ScheduleManifest]:
        return self._set_task_status(task_id, ScheduleStatus.DELETED)

    def manual_trigger(self, task_id: str) -> Optional[ScheduleExecutionRecord]:
        task = self.schedule_repo.get_task(task_id)
        if not task or task.status == ScheduleStatus.DELETED:
            return None
        return self._execute_task(task, self._now())

    def scan_due_tasks(self, now: Optional[datetime] = None) -> ScheduleScanResult:
        current_time = now or self._now()
        due_tasks = [task for task in self.schedule_repo.list_tasks() if self._is_due(task, current_time)]
        triggered = 0
        skipped = 0
        for task in due_tasks:
            if self._should_skip_for_misfire(task, current_time):
                skipped += 1
                continue
            if self._execute_task(task, current_time):
                triggered += 1
            else:
                skipped += 1
        return ScheduleScanResult(
            batch_id=uuid.uuid4().hex,
            scan_time=current_time.isoformat(),
            matched_task_count=len(due_tasks),
            triggered_task_count=triggered,
            skipped_task_count=skipped,
        )

    def _set_task_status(self, task_id: str, status: ScheduleStatus) -> Optional[ScheduleManifest]:
        task = self.schedule_repo.get_task(task_id)
        if not task:
            return None
        task.status = status
        if status == ScheduleStatus.ENABLED:
            if task.trigger.trigger_type == TriggerRuleType.ONCE:
                task.next_trigger_at = task.trigger.run_at
            else:
                task.next_trigger_at = self._compute_next_trigger(task.trigger, self._now())
        elif status == ScheduleStatus.DELETED:
            task.next_trigger_at = None
        task.version += 1
        return self.schedule_repo.save_task(task)

    def _build_task_query_item(self, task: ScheduleManifest) -> ScheduleTaskQueryItem:
        latest_record = next(iter(self.schedule_repo.list_records(task.task_id, 1)), None)
        return ScheduleTaskQueryItem(
            task_id=task.task_id,
            status=task.status,
            next_trigger_at=task.next_trigger_at,
            last_execution_status=latest_record.status.value if latest_record else "none",
            last_execution_at=latest_record.finished_at if latest_record else None,
            last_error_summary=self._extract_error_summary(latest_record),
        )

    def _extract_error_summary(self, record: Optional[ScheduleExecutionRecord]) -> Optional[str]:
        if not record or not record.structured_error:
            return None
        return str(record.structured_error.get("error_message") or record.structured_error.get("message"))

    def _is_due(self, task: ScheduleManifest, now: datetime) -> bool:
        if task.status != ScheduleStatus.ENABLED or not task.next_trigger_at:
            return False
        return self._parse_dt(task.next_trigger_at) <= now

    def _should_skip_for_misfire(self, task: ScheduleManifest, now: datetime) -> bool:
        scheduled_at = self._parse_dt(task.next_trigger_at) if task.next_trigger_at else now
        if (now - scheduled_at).total_seconds() <= 60:
            return False
        if task.misfire_policy == ScheduleMisfirePolicy.FIRE_ONCE:
            return False
        reason = "misfire ignored" if task.misfire_policy == ScheduleMisfirePolicy.IGNORE else "misfire rescheduled"
        self._save_skip_record(task, scheduled_at, reason)
        task.next_trigger_at = self._compute_next_trigger(task.trigger, scheduled_at)
        task.version += 1
        self.schedule_repo.save_task(task)
        return True

    def _execute_task(
        self,
        task: ScheduleManifest,
        triggered_at: datetime,
    ) -> Optional[ScheduleExecutionRecord]:
        if task.task_id in self._running_task_ids and task.concurrency_policy == ScheduleConcurrencyPolicy.SKIP:
            return self._save_skip_record(task, triggered_at, "concurrency skipped")
        self._running_task_ids.add(task.task_id)
        try:
            return self._run_execution(task, triggered_at)
        finally:
            self._running_task_ids.discard(task.task_id)

    def _run_execution(
        self,
        task: ScheduleManifest,
        triggered_at: datetime,
    ) -> ScheduleExecutionRecord:
        started_at = self._now()
        retry_count = 0
        outcome = self._execute_target(task, triggered_at)
        while not outcome.is_success and retry_count < task.max_retry_count:
            retry_count += 1
            outcome = self._execute_target(task, triggered_at)
        finished_at = self._now()
        record = ScheduleExecutionRecord(
            record_id=uuid.uuid4().hex,
            task_id=task.task_id,
            status=ScheduleExecutionStatus.SUCCESS if outcome.is_success else ScheduleExecutionStatus.FAILED,
            triggered_at=triggered_at.isoformat(),
            started_at=started_at.isoformat(),
            finished_at=finished_at.isoformat(),
            idempotency_key=f"{task.task_id}:{triggered_at.isoformat()}",
            result_summary=outcome.result_summary if outcome.is_success else None,
            structured_error=outcome.structured_error if not outcome.is_success else None,
            retry_count=retry_count,
        )
        task.last_triggered_at = triggered_at.isoformat()
        task.next_trigger_at = self._compute_next_trigger(task.trigger, triggered_at)
        if task.trigger.trigger_type == TriggerRuleType.ONCE:
            task.status = ScheduleStatus.COMPLETED
        task.version += 1
        self.schedule_repo.save_task(task)
        return self.schedule_repo.save_record(record)

    def _save_skip_record(
        self,
        task: ScheduleManifest,
        triggered_at: datetime,
        reason: str,
    ) -> ScheduleExecutionRecord:
        record = ScheduleExecutionRecord(
            record_id=uuid.uuid4().hex,
            task_id=task.task_id,
            status=ScheduleExecutionStatus.SKIPPED,
            triggered_at=triggered_at.isoformat(),
            finished_at=self._now().isoformat(),
            idempotency_key=f"{task.task_id}:{triggered_at.isoformat()}",
            structured_error={"message": reason},
        )
        return self.schedule_repo.save_record(record)

    def _execute_target(
        self,
        task: ScheduleManifest,
        triggered_at: datetime,
    ) -> ScheduleExecutionOutcome:
        if task.execution_target_type == ScheduleExecutionTargetType.AGENT_SESSION:
            if self.execution_handler is None:
                return ScheduleExecutionOutcome(
                    is_success=False,
                    structured_error={"message": "Agent schedule execution is not configured"},
                )
            return self.execution_handler.execute(task, triggered_at)
        if self.mcs_execution_handler is not None:
            return self.mcs_execution_handler(task, triggered_at)
        return self._execute_mcs_target(task)

    def _execute_mcs_target(self, task: ScheduleManifest) -> ScheduleExecutionOutcome:
        response = self.runtime.execute(task.snapshot_id or "", task.method_name, task.args_template)
        return ScheduleExecutionOutcome(
            is_success=response.is_success,
            result_summary=response.return_data if response.is_success else None,
            structured_error=(
                response.structured_error.model_dump()
                if response.structured_error
                else None
            ),
        )

    def _compute_next_trigger(self, trigger: TriggerRuleManifest, base_time: datetime) -> Optional[str]:
        if trigger.trigger_type == TriggerRuleType.ONCE:
            return None
        if trigger.trigger_type == TriggerRuleType.INTERVAL:
            seconds = max(int(trigger.interval_seconds or 0), 1)
            return (base_time + timedelta(seconds=seconds)).isoformat()
        return self._next_cron_time(str(trigger.cron_expression or ""), base_time).isoformat()

    def _next_cron_time(self, expression: str, base_time: datetime) -> datetime:
        error = cron_expression_error(expression)
        if error:
            raise ValueError(error)
        fields = expression.split()
        minute_field, hour_field, day_field, month_field, weekday_field = fields
        candidate = base_time.astimezone(timezone.utc).replace(second=0, microsecond=0) + timedelta(minutes=1)
        for _ in range(366 * 24 * 60):
            if (
                self._cron_match(minute_field, candidate.minute, 0, 59)
                and self._cron_match(hour_field, candidate.hour, 0, 23)
                and self._cron_match(day_field, candidate.day, 1, 31)
                and self._cron_match(month_field, candidate.month, 1, 12)
                and self._cron_match(weekday_field, (candidate.weekday() + 1) % 7, 0, 6)
            ):
                return candidate
            candidate += timedelta(minutes=1)
        raise ValueError(f"Unable to resolve cron expression: {expression}")

    def _cron_match(self, field: str, value: int, min_value: int, max_value: int) -> bool:
        if field == "*":
            return True
        if field.startswith("*/"):
            step = int(field[2:])
            return step > 0 and (value - min_value) % step == 0
        allowed = {
            int(part)
            for part in field.split(",")
            if part.isdigit() and min_value <= int(part) <= max_value
        }
        return value in allowed

    def _parse_dt(self, raw_value: str) -> datetime:
        value = raw_value.replace("Z", "+00:00")
        parsed = datetime.fromisoformat(value)
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)

    def _now(self) -> datetime:
        return datetime.now(timezone.utc)
