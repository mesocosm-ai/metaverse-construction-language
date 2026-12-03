# Metaverse Construction Language (MCL)

MCL is a declarative page language and its paired service language MCS. This
repository is the open-source home of the MCL SDK:

- `sdk/` — the lowest-level Python SDK: `pyproject.toml`, `src/mcl_sdk`
  (contract, parser, compiler, runtime, scheduler, host ports) and `tests/`.
- `sdk/src/mcl_sdk/server` — standalone file-backed reference host for the host
  Space sidebar (`python -m mcl_sdk.server`).
- `browser/` — `@mcl/browser-renderer`, the browser rendering package.
- `host/` — `@mcl/extension`, the an agent host (host) bundle that exposes
  MCL/MCS tools, the session Space catalog, the right-sidebar renderer, and the
  `/` Space reference.
- `docs/` — design and integration notes.

The SDK is framework-only: it never imports a host or a specific host. A host
implements the ports it needs; the reference host serves file Spaces and the
same runtime contract as a host.

## Quick start

```sh
cd sdk
python3.11 -m venv .venv
. .venv/bin/activate
pip install -e '.[dev]'
pytest
python tests/run_golden_cases.py
```

The three units are deliberately separate: `sdk/` is language/runtime only,
`browser/` is the renderer, and `host/` is the plugin.

Browser renderer:

```sh
cd browser
npm ci
npm test
npm run build
```

host plugin (host packages are not published to npm yet, so link the local host
runtime closure first):

```sh
cd host
npm install
host_REPO=/path/to/deepseek-harness-master node ../scripts/link-host-runtime.mjs
npm run build
npm test
npm pack
```

## an agent host

The package is a formal host bundle (`host.bundle` + `host.client`):

```sh
host plugin --profile desktop add ./host/extension-0.3.0.tgz
```

It adds the `MCL Space` right-sidebar tab, the `/` Spaces reference, and the
session default Space. The Host proxies Space runtime calls to
`hostEndpoint`; `endpoint` remains the MCL tool runtime.

Standalone reference host:

```sh
python -m mcl_sdk.server --spaces-root ./spaces --port 8765
```

Then use `endpoint: http://127.0.0.1:8765/api/internal/mcl` and
`hostEndpoint: http://127.0.0.1:8765/api/space`.

Each tool accepts an optional `space` value (the Space path or id). With a
session selection from `/` or the sidebar, omission uses that Space; otherwise
exactly one bound Space is required. See `docs/host-space-plugin.zh.md` and
`docs/space-architecture.zh.md`.

## License

MIT. See [LICENSE](LICENSE).
