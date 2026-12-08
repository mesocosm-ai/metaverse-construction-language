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
      - ~/mcl-spaces   # must be an existing absolute directory
```

## License

MIT. See [LICENSE](LICENSE).
