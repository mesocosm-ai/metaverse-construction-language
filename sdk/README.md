# MCL SDK (Python)

The lowest-level Python package for the Metaverse Construction Language: language
contracts, parser, compiler, rendered artifacts, runtime, scheduler, Space
registry, and the standalone reference host `python -m mcl_sdk.server`.

The SDK is framework-only. It does not import a specific host product, and it
does not depend on the browser package at runtime. The browser renderer is
published as `@mcl/browser-renderer`; the official documentation is at
<https://www.mesocosm.im/docs>.

> **Try MCL in Mesocosm:** Mesocosm ships a dedicated MCL harness with Spaces,
> the runtime, and an agent in one workspace. [Download Mesocosm](https://www.mesocosm.im/download).

## Install from source

At the 0.7.0 baseline the package is installed from the repository.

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

## File icons

`.mcl` and `.mcs` files carry their own icons. The SDK ships the artwork and a
small installer that registers both types with the operating system, so Finder,
Explorer, and Linux file managers show a page icon and a service icon instead of
a generic document:

```sh
mcl-file-icons install    # idempotent; safe to run on every launch
mcl-file-icons status     # is it installed, and where?
mcl-file-icons uninstall  # remove every registration this SDK made
```

`python -m mcl_sdk.file_icons` is equivalent, and every subcommand accepts
`--json`. The same calls exist in Python:

```python
from mcl_sdk.file_icons import icon_path, install, status, svg_path

icon_path("mcl", "png", 256)   # shipped raster, 16 … 1024 px
icon_path("mcs", "icns")       # macOS document icon
svg_path("mcl", "mono")        # color | mono | reverse
install(dry_run=True)          # report what would change
```

| Platform | What is installed |
| :--- | :--- |
| macOS | A minimal helper bundle in `~/Library/Application Support/mcl-sdk/File Icons/` that exports `im.mesocosm.mcl` and `im.mesocosm.mcs` with their `.icns` icons, registered with LaunchServices |
| Windows | Per-user ProgIDs and `DefaultIcon` values under `HKCU\Software\Classes`, plus the `.ico` files in `%LOCALAPPDATA%\mcl-sdk\File Icons\` |
| Linux | A `shared-mime-info` package in `~/.local/share/mime/packages/` and hicolor theme icons in `~/.local/share/icons/hicolor/` |

Installing only teaches the system which icon belongs to each type: the default
editor keeps opening the file. If Finder keeps a stale icon, relaunch it; the
installer reports the exact command it ran so the reason is never a guess.

Both types share one identity everywhere, so a file keeps the same icon no
matter which product registered it first: UTI `im.mesocosm.mcl` /
`im.mesocosm.mcs`, MIME `text/x-mcl` / `text/x-mcs`.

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
- Python SDK: <https://www.mesocosm.im/docs/sdk/python>
- Renderer: <https://www.mesocosm.im/docs/sdk/renderer>
- Runtime and capabilities: <https://www.mesocosm.im/docs/mcl/runtime>
- Multi-page and collections: <https://www.mesocosm.im/docs/mcl/routing>
- Versioning and compatibility: <https://www.mesocosm.im/docs/sdk/compatibility>
- License: MIT, see [`../LICENSE`](../LICENSE). Third-party components are
  listed in [`../THIRD-PARTY.md`](../THIRD-PARTY.md).

## License

MIT. See [`../LICENSE`](../LICENSE).
