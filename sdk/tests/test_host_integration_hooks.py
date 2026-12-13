"""Host integration hooks used by shared-snapshot Space runtimes.

A host may execute a routed page method against one shared Space snapshot
instead of saving one snapshot per route (the a host does this).  Two
additive hooks keep that model correct without changing reference-host behaviour:

* ``invalidate_method_cache`` rebuilds the method index after a host merges a
  routed page's methods into the snapshot;
* ``execution_context["page_view_snapshot"]`` resolves ``get_view_component``
  against the routed page's artifact instead of the entry page.
"""

from __future__ import annotations

from mcl_sdk.application.compiler.orchestrator import CompileOrchestrator, CompileRequest
from mcl_sdk.application.compiler.page_compiler import PageArtifactCompiler
from mcl_sdk.application.runtime.executor import MCSExecutionRuntime, ServiceFallbackManager
from mcl_sdk.domain.contract.schema import ExecutionIRMethod, LanguageType
from mcl_sdk.infrastructure.repository.snapshot_repo import SnapshotRepository

ENTRY_VIEW = """<view>
[button]
    {"id": "entry_btn", "text": "Entry"}
</view>"""

PAGE_VIEW = """<view>
[button]
    {"id": "page_btn", "text": "Page"}
<text>
    {"id": "page_label", "text": "Page label"}
</view>"""


def _page_method(code: str, *, name: str = "read_page_btn", namespace: str = "page") -> ExecutionIRMethod:
    return ExecutionIRMethod(
        method_name=name,
        namespace=namespace,
        route="/",
        flow_steps=[{"type": "raw_code", "code": code}],
    )


def _compile(orchestrator: CompileOrchestrator, source: str):
    return orchestrator.compile(
        CompileRequest(
            source_code=source,
            language_type=LanguageType.MCL,
            contract_version="2.2.0",
            profile_name="strict",
            target="browser",
            runtime_mode="compat",
        )
    )


def test_page_view_snapshot_resolves_the_routed_page_components() -> None:
    orchestrator = CompileOrchestrator()
    repo = SnapshotRepository()
    entry = _compile(orchestrator, ENTRY_VIEW)
    page = _compile(orchestrator, PAGE_VIEW)
    entry.executable_artifacts = {
        "methods": [
            _page_method(
                "component = self.get_view_component('page_btn')\n"
                "return {'exists': component.exists, 'name': component.component_name}"
            )
        ]
    }
    repo.save(entry)
    repo.save(page)
    runtime = MCSExecutionRuntime(ServiceFallbackManager(), repo)

    with_context = runtime.execute(
        entry.snapshot_id,
        "read_page_btn",
        {},
        execution_context={"page_view_snapshot": page},
        namespace="page",
    )
    assert with_context.is_success, with_context.structured_error
    assert with_context.method_return_data == {"exists": True, "name": "button"}

    # Without the hook the entry view is used and the routed component is
    # reported missing (the pre-hook behaviour).
    without_context = runtime.execute(
        entry.snapshot_id,
        "read_page_btn",
        {},
        namespace="page",
    )
    assert without_context.is_success, without_context.structured_error
    assert without_context.method_return_data == {"exists": False, "name": ""}


def test_invalidate_method_cache_sees_host_merged_methods() -> None:
    orchestrator = CompileOrchestrator()
    repo = SnapshotRepository()
    snapshot = _compile(orchestrator, ENTRY_VIEW)
    snapshot.executable_artifacts = {
        "methods": [
            _page_method("return {'ok': 1}", name="first"),
        ]
    }
    repo.save(snapshot)
    runtime = MCSExecutionRuntime(ServiceFallbackManager(), repo)

    assert runtime.execute(snapshot.snapshot_id, "first", {}, namespace="page").is_success

    # A host merges a routed page's method into the same snapshot.
    snapshot.executable_artifacts["methods"].append(_page_method("return {'ok': 2}", name="second"))
    stale = runtime.execute(snapshot.snapshot_id, "second", {}, namespace="page")
    assert not stale.is_success
    assert stale.structured_error is not None
    assert stale.structured_error.error_code == "METHOD_NOT_FOUND"

    runtime.invalidate_method_cache(snapshot.snapshot_id)
    fresh = runtime.execute(snapshot.snapshot_id, "second", {}, namespace="page")
    assert fresh.is_success, fresh.structured_error
    assert fresh.method_return_data == {"ok": 2}


def test_page_artifact_cache_separates_runtime_modes() -> None:
    compiler = PageArtifactCompiler()
    legacy = compiler.compile_page(
        route="/",
        source=PAGE_VIEW,
        contract_version="2.2.0",
        runtime_mode="legacy",
    )
    compat = compiler.compile_page(
        route="/",
        source=PAGE_VIEW,
        contract_version="2.2.0",
        runtime_mode="compat",
    )

    assert legacy is not compat
    assert compiler.snapshot_for(legacy, "2.2.0", "legacy") is not None
    assert compiler.snapshot_for(compat, "2.2.0", "compat") is not None
    # The old three-argument lookup keeps working for callers that do not use
    # runtime modes; it resolves the legacy entry it was cached under.
    assert compiler.snapshot_for(legacy, "2.2.0") is not None
