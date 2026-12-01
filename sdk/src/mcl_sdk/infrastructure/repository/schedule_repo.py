import copy
from typing import Dict, List, Optional

from ...domain.contract.schema import ScheduleExecutionRecord, ScheduleManifest, ScheduleStatus


class ScheduleRepository:
    def __init__(self) -> None:
        self._tasks: Dict[str, ScheduleManifest] = {}
        self._records: Dict[str, List[ScheduleExecutionRecord]] = {}

    def save_task(self, task: ScheduleManifest) -> ScheduleManifest:
        self._tasks[task.task_id] = copy.deepcopy(task)
        return copy.deepcopy(task)

    def get_task(self, task_id: str) -> Optional[ScheduleManifest]:
        task = self._tasks.get(task_id)
        return copy.deepcopy(task) if task else None

    def delete_task(self, task_id: str) -> None:
        self._tasks.pop(task_id, None)
        self._records.pop(task_id, None)

    def list_tasks(
        self,
        space_id: Optional[str] = None,
        status: Optional[ScheduleStatus] = None,
    ) -> List[ScheduleManifest]:
        tasks = list(self._tasks.values())
        if space_id:
            tasks = [task for task in tasks if task.space_id == space_id]
        if status:
            tasks = [task for task in tasks if task.status == status]
        return [copy.deepcopy(task) for task in sorted(tasks, key=lambda item: item.task_id)]

    def save_record(self, record: ScheduleExecutionRecord) -> ScheduleExecutionRecord:
        self._records.setdefault(record.task_id, []).append(copy.deepcopy(record))
        self._records[record.task_id] = self._records[record.task_id][-100:]
        return copy.deepcopy(record)

    def list_records(self, task_id: str, limit: int = 100) -> List[ScheduleExecutionRecord]:
        records = self._records.get(task_id, [])
        return [copy.deepcopy(record) for record in records[-limit:]][::-1]
