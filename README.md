# Metaverse Construction Language (MCL)

MCL is a declarative page language and its paired service language MCS. This
repository is the open-source home of the MCL SDK:

- `src/mcl_sdk` — Python contract, parser, compiler, runtime, scheduler, and
  host-facing ports (including the Space registry).
- `browser/` — `@mcl/browser-renderer`, the browser rendering package.
- `host/` — `@mcl/extension`, the an agent host (host) Cordis plugin that
  exposes MCL/MCS tools to an agent.
- `docs/` — design and integration notes.
- `tests/` — contract and golden-case tests.

The SDK is framework-only: it never imports a host or a specific host. A host
implements the ports it needs; a file-backed reference host lives in
`src/mcl_sdk/host/`.

## Quick start

```sh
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

host plugin (host packages are not published to npm yet, so link the local host
runtime closure first):

```sh
host_RUNTIME_ROOT=/path/to/host/local/host_runtime node scripts/link-host-runtime.mjs
cd host
npm test
npm run build
```

## an agent host

Mount the plugin with a Cordis patch, for example:

```yaml
- insert:
    - id: mcl
      name: '@mcl/extension'
      config:
        endpoint: 'http://127.0.0.1:8765/api/internal/mcl'
        contractVersion: '2.0.0'
        profile: strict
        spaces:
          - id: 'space-alpha'
            path: 'alpha'
            name: 'Alpha'
            description: 'First bound Space.'
```

Each tool accepts an optional `space` value (the Space path or id). Omit it only
when exactly one Space is bound; otherwise the tool returns `SPACE_REQUIRED`
with the available paths. See `docs/space-architecture.zh.md`.

## License

MIT. See [LICENSE](LICENSE).
