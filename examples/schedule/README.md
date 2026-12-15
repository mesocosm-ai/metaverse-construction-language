# schedule — declarative schedules

An MCS `schedule <name>:` declaration compiles into a schedule manifest. The
manifest names the method, trigger, and policy; the host decides when to run it.

## What the example shows

`main.mcs` declares:

- `hourly_refresh`, an interval schedule (3600 seconds) that invokes
  `refresh_events`;
- a policy of `skip` on concurrent runs, `ignore` for misfires, no retries, and
  a 60-second timeout.

The reference host can list, create, pause, resume, and delete schedule records
through `/api/internal/mcl/schedule`, but it does not run a timer loop. To run
declared manifests, use the Python API:

```python
from mcl_sdk.application.compiler.orchestrator import CompileOrchestrator, CompileRequest
from mcl_sdk.domain.contract.schema import LanguageType

source = open("examples/schedule/main.mcs", encoding="utf-8").read()
snapshot = CompileOrchestrator().compile(CompileRequest(
    source_code=source,
    language_type=LanguageType.MCS,
    contract_version="2.2.0",
    profile_name="strict",
    runtime_mode="strict",
))
manifests = snapshot.executable_artifacts["schedule_manifests"]
print([item["name"] for item in manifests])
```

A real host registers the manifests with
`GatewayService.register_declared_schedules(...)` and calls
`ScheduleService.scan_due_tasks()` on a timer. The schedule contract is
documented at <https://www.mesocosm.im/docs/mcl/services#schedules>.

## One-click check

```sh
python scripts/verify_examples.py
```

The verifier compiles `main.mcs` and asserts that `hourly_refresh` is present in
the compiled manifests.
