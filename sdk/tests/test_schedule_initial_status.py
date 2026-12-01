"""Runtime schedule creation must be able to start paused.

A package import creates tasks on behalf of a user who has not reviewed them
yet, so the created task must never become due before it is persisted. These
tests pin the two properties the local client relies on:

* ``initial_status`` is honoured by the scheduler layer (not overwritten to
  ENABLED);
* a non-enabled task has no ``next_trigger_at``, so the scan window can never
  match it.
"""

from datetime import datetime, timedelta, timezone

from mcl_sdk.application.runtime.scheduler import ScheduleService
from mcl_sdk.domain.contract.schema import (
    ScheduleManifest,
    ScheduleStatus,
    TriggerRuleManifest,
    TriggerRuleType,
)
from mcl_sdk.infrastructure.repository.schedule_repo import ScheduleRepository


def _service() -> tuple[ScheduleService, ScheduleRepository]:
    repo = ScheduleRepository()
    return ScheduleService(runtime=None, snapshot_repo=None, schedule_repo=repo), repo


def _task() -> ScheduleManifest:
    return ScheduleManifest(
        task_id="task-1",
        space_id="space-1",
        task_name="daily-report",
        trigger=TriggerRuleManifest(
            trigger_type=TriggerRuleType.CRON,
            cron_expression="0 9 * * *",
            timezone="UTC",
        ),
        method_name="build_report",
    )


def test_create_runtime_task_defaults_to_enabled():
    service, repo = _service()

    created = service.create_runtime_task("snap-1", _task())

    assert created.status == ScheduleStatus.ENABLED
    assert repo.get_task("task-1").status == ScheduleStatus.ENABLED


def test_create_runtime_task_can_start_paused():
    service, repo = _service()

    created = service.create_runtime_task("snap-1", _task(), initial_status=ScheduleStatus.PAUSED)

    stored = repo.get_task("task-1")
    assert created.status == ScheduleStatus.PAUSED
    assert created.next_trigger_at is None
    assert stored.status == ScheduleStatus.PAUSED
    assert stored.next_trigger_at is None


def test_paused_task_is_never_due():
    service, _repo = _service()
    service.create_runtime_task("snap-1", _task(), initial_status=ScheduleStatus.PAUSED)

    result = service.scan_due_tasks(now=datetime.now(timezone.utc) + timedelta(days=2))

    assert result.matched_task_count == 0
    assert result.triggered_task_count == 0
