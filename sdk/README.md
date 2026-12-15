# MCL SDK (Python)

The lowest-level Python package for the Metaverse Construction Language: language
contracts, parser, compiler, rendered artifacts, runtime, scheduler, Space
registry, and the standalone reference host `python -m mcl_sdk.server`.

The SDK is framework-only. It does not import a specific host product, and it
does not depend on the browser package at runtime. The browser renderer lives in
[`../browser/`](../browser/); the runtime contract and design notes live in
[`../docs/`](../docs/); the public release scope is in
[`../docs/open-source-scope.md`](../docs/open-source-scope.md).

## Install from source

At the 0.6.0 baseline the package is installed from the repository.

```sh
cd ..
python3.11 -m venv .venv
. .venv/bin/activate
pip install -e 'sdk[dev]'
cd sdk
pytest -q
python tests/run_golden_cases.py
```

The distribution name is `mcl-sdk`; the import name is always `mcl_sdk`. The
package has no third-party runtime dependencies.

## Reference host

```sh
cd ..
python -m mcl_sdk.server --spaces-root ./examples --port 8765
```

The host serves file-backed Spaces over loopback. It reads `SPACE.md`,
`main.mcl`, `main.mcs`, and sub-pages, compiles on demand, and persists data
through the reference data store. A production host adds authentication, TLS,
quotas, and durable storage.

## Public entry points

| Module | Entry | Purpose |
| :--- | :--- | :--- |
| `mcl_sdk.application.compiler.orchestrator` | `CompileOrchestrator`, `CompileRequest` | Compile one MCL or MCS source |
| `mcl_sdk.application.compiler.page_compiler` | `PageArtifactCompiler` | Compile one page route |
| `mcl_sdk.application.runtime.executor` | `MCSExecutionRuntime` | Execute methods against a snapshot |
| `mcl_sdk.application.runtime.datastore` | `DataStorePort`, `InMemoryDataStore` | Store `db` collections |
| `mcl_sdk.application.runtime.scheduler` | `ScheduleService` | Register and scan declared schedules |
| `mcl_sdk.infrastructure.repository.snapshot_repo` | `SnapshotRepository` | Keep snapshots by id |
| `mcl_sdk.infrastructure.gateway.api` | `GatewayService` | Group compile, execute, and schedule operations |
| `mcl_sdk.host.filesystem` | `FileSpaceRegistry`, `FileSpaceSourceStore` | File-backed Spaces and source edits |
| `mcl_sdk.infrastructure.capabilities` | `CapabilityRuntime` | Host capability ports and their configuration |

## Space layout and runtime modes

```text
spaces/
  alpha/
    SPACE.md
    main.mcl
    main.mcs
    data.json       # optional; written after a mutating call
    sub_pages/
      detail.mcl
```

`SPACE.md` frontmatter supplies `name`, `description`, and optionally `runtime:
strict | compat | legacy`. The default mode is `compat`; `MCL_RUNTIME_MODE`
changes the host default. Contract 2.2.0 is broadcast in `strict` and `compat`;
`legacy` uses 2.0.0.

Page and service methods have separate namespaces. `self.<name>` calls a page
method, `mcs.<name>` calls a service method, and a bare namespace miss is an
error rather than an implicit fallback.

## Documentation

- Language, runtime, and SDK documentation: <https://www.mesocosm.im/docs>
- Contract and migration notes in this repository:
  - [`../docs/runtime-v2-contract.zh.md`](../docs/runtime-v2-contract.zh.md)
  - [`../docs/runtime-v2-migration.zh.md`](../docs/runtime-v2-migration.zh.md)
  - [`../docs/runtime-capabilities.zh.md`](../docs/runtime-capabilities.zh.md)
  - [`../docs/multi-page-and-collections.zh.md`](../docs/multi-page-and-collections.zh.md)
- Changelog: [`CHANGELOG.md`](CHANGELOG.md)
- Examples: [`../examples/`](../examples/README.md)
- License: MIT, see [`../LICENSE`](../LICENSE). Third-party components are
  listed in [`../THIRD-PARTY.md`](../THIRD-PARTY.md).

## License

MIT. See [`../LICENSE`](../LICENSE).
