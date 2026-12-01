from typing import Dict, Optional
from ...application.compiler.snapshot import CompileSnapshot

class SnapshotRepository:
    def __init__(self):
        self._snapshots: Dict[str, CompileSnapshot] = {}
        
    def save(self, snapshot: CompileSnapshot) -> None:
        self._snapshots[snapshot.snapshot_id] = snapshot
        
    def get(self, snapshot_id: str) -> Optional[CompileSnapshot]:
        return self._snapshots.get(snapshot_id)
        
    def get_latest_success(self) -> Optional[CompileSnapshot]:
        success_snapshots = [
            s for s in self._snapshots.values() if s.overall_status.value == "success"
        ]
        if success_snapshots:
            return success_snapshots[-1]
        return None
