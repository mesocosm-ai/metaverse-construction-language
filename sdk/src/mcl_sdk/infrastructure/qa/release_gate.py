from .diff_analyzer import ConsistencyReport

class ReleaseGate:
    def __init__(self):
        pass
        
    def evaluate(self, report: ConsistencyReport) -> bool:
        if report.is_release_allowed:
            print(f"✅ Release Gate PASSED. Passed cases: {report.passed_cases}/{report.total_cases}")
            return True
        else:
            print(f"❌ Release Gate FAILED. Blocking diffs: {report.blocking_diffs}")
            for reason in report.failure_reasons:
                print(f" - {reason}")
            return False
