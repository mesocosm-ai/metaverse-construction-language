# Metaverse Construction Language (MCL)

MCL is a declarative page language and its paired service language MCS. This
repository is the home of the language SDK and its browser renderer:

- `sdk/` — the lowest-level Python SDK: `pyproject.toml`, `src/mcl_sdk`
  (contract, parser, compiler, runtime, scheduler, host ports) and `tests/`.
- `sdk/src/mcl_sdk/server` — standalone file-backed reference host for the host
  Space sidebar (`python -m mcl_sdk.server`).
- `browser/` — `@mcl/browser-renderer`, the browser rendering package.
- `scripts/mcl-reference-host.sh` — start/stop the reference host outside host.
- `docs/` — design and integration notes, including the Runtime V2 contract
  ([`docs/runtime-v2-contract.zh.md`](docs/runtime-v2-contract.zh.md)), migration
  guide and baseline.

The host extension (`@mcl/extension`: MCL/MCS tools, Space catalog,
right-sidebar renderer, `/` Space reference) is a separate repository:
[mesocosm-ai](https://github.com/mesocosm-ai).
The plugin ships its own prebuilt browser half, so installing it never needs
this repository or a Node toolchain.

The SDK is framework-only: it never imports a host or a specific host. A host
implements the ports it needs; the reference host serves file Spaces and the
same runtime contract as the a host.

## Runtime 2.2 (SDK 0.4.0)

The structured executor now covers `lambda`, synchronous `with`, `ord`/`chr`,
`raise ... from` and starred unpacking, and can run methods through host
capability ports instead of the host environment:

- `http`, `urls`, `files`, `documents`, `env`, `tasks` — deny-by-default,
  allowlisted, size/time bounded, audited. See
  [`docs/runtime-capabilities.zh.md`](docs/runtime-capabilities.zh.md).
- `MCL_CAP_COMPAT_IMPORTS=1` opts into lowering the corpus' `urllib`/open/
  `os.path`/`zipfile`/`xml`/`csv`/`io`/`html`/`zlib` shapes onto those ports;
  it is off by default so existing Spaces keep their current behavior.
- A compiled closure engine (`MCL_EXEC_ENGINE=compiled`) exists but the
  benchmark currently favors the tree interpreter, which stays the default.
- Contract version is `2.2.0`; `compat` remains the default mode and `legacy`
  remains available for full rollback.

## Component contract (SDK 0.5.0)

Built-in components are now described by a single registry and two generated
artifacts (`contracts/components.json` and
`browser/src/render/componentContract.generated.ts`). The new P0/P1 primitives
are `table`/`data_grid`, `tab_view`, `dialog`, `notice`, `form_field`, `badge`,
`avatar`, `progress`, `pagination`, `tooltip`, `popover`, `menu`/`dropdown`.

Existing Spaces keep using `modal`/`tabs`/`tab_item`/`toast` as universal
components: those names are deliberately **not** registered as built-ins. See
[`docs/components.zh.md`](docs/components.zh.md) and the
[`MCL-COMP-*` diagnostics](docs/runtime-v2-contract.zh.md).

```sh
python scripts/generate-component-contract.py          # regenerate artifacts
python scripts/generate-component-contract.py --check  # CI drift check
```

## Renderer adapters (SDK 0.6.0, T3)

DOM is still the default renderer. T3 adds a renderer-neutral adapter contract
(virtual tree → layout → paint commands → hit testing / events), a Canvas 2D
narrow prototype and a native-surface contract spike:

- `renderAdapterType: "canvas"` paints boxes/text/buttons/inputs/lists/modals
  with a 2D surface; unsupported components fall back to a positioned DOM
  subtree (hybrid rendering). Inputs use a host overlay so IME/caret/clipboard
  stay native.
- `renderAdapterType: "native"` requires `rendererOptions.native.surface`; the
  recording-surface spike proves text/box/button/list + scroll + input/IME.
- The capability matrix is generated from the component registry:
  `contracts/renderer-capability.json` and
  `browser/src/render/adapter/capabilityMatrix.generated.ts`.

```sh
python scripts/generate-renderer-capability.py --check  # matrix drift check
cd browser && npm run bench:adapter                      # DOM vs Canvas evidence
```

See [`docs/renderer-adapter-contract.zh.md`](docs/renderer-adapter-contract.zh.md)
and the [Go/No-Go report](docs/render-native-go-no-go.zh.md) (decision: keep DOM
as the default; Canvas is an explicit opt-in prototype).

## Quick start

```sh
cd sdk
python3.11 -m venv .venv
. .venv/bin/activate
pip install -e '.[dev]'
pytest
python tests/run_golden_cases.py
```

Browser renderer:

```sh
cd browser
npm ci
npm test
npm run build
npm run bench:adapter   # optional: DOM vs Canvas fixture benchmark
```

## Reference host

The reference host is a standard-library-only HTTP server for file-backed
Spaces. It serves both halves the host plugin needs: `/api/internal/mcl/*` for
the tools and `/api/space/*` for the sidebar.

```sh
# from the repository root, after `pip install -e 'sdk[dev]'`
scripts/mcl-reference-host.sh start     # default spaces root ~/mcl-spaces
# Spaces run in `compat` by default; set `runtime: strict|compat|legacy` in
# SPACE.md or MCL_RUNTIME_MODE to change the default.
scripts/mcl-reference-host.sh status
scripts/mcl-reference-host.sh stop
```

or run it in the foreground:

```sh
python -m mcl_sdk.server --spaces-root ./spaces --port 8765
```

A Space is a directory:

```text
spaces/
  alpha/
    SPACE.md
    main.mcl
    main.mcs
    data.json      # optional, written back by the runtime
```

Point the plugin at it in the profile patch:

```yaml
- id: mcl
  config:
    endpoint: 'http://127.0.0.1:8765/api/internal/mcl'
    hostEndpoint: 'http://127.0.0.1:8765/api/space'
```

Each tool accepts an optional `space` value (the Space path or id). With a
session selection from `/` or the sidebar, omission uses that Space; otherwise
exactly one bound Space is required. See `docs/space-architecture.zh.md` and
`docs/multi-page-and-collections.zh.md`; the plugin-side contract lives in the
plugin repository's `docs/`.

### Letting the agent write Space sources

host runs file tools under a sandbox that only allows the session workspace. Add
the spaces root to the profile's `sandbox-policy` `additionalWritableRoots`, or
every write into a Space asks for approval:

```yaml
- id: sandbox-policy
  config:
    mode: !!js process.env.MCL_PERMISSION_MODE ?? 'workspace-write'
    workspaceRoot: !!js process.cwd()
    additionalWritableRoots:
      - /path/to/mcl-spaces   # must be an existing absolute directory
```

## License

MIT. See [LICENSE](LICENSE).
