# Contributing to MCL

Thanks for helping improve the Metaverse Construction Language (MCL) and its
core SDK. This repository covers the language, the Python SDK, the reference
host, the browser renderer, the contracts, and the examples. Host-specific
plugins and adapters live outside this repository and are not in scope here.

By submitting a pull request you agree that your contribution is licensed under
the repository's MIT License (inbound = outbound). No separate CLA is required.

## Development environment

Requirements:

- Python 3.11 or newer.
- Node.js 20 or 22 for the browser package.

Set up the Python SDK from the repository root:

```sh
python3.11 -m venv .venv
. .venv/bin/activate
pip install -e 'sdk[dev]'
pytest sdk -q
python sdk/tests/run_golden_cases.py
```

Run the generated-artifact checks and the example verifier:

```sh
python scripts/generate-component-contract.py --check
python scripts/generate-renderer-capability.py --check
python scripts/verify_examples.py
python scripts/check_repo_hygiene.py
```

Set up the browser renderer:

```sh
cd browser
npm ci
npm test
npm run build
```

## Before opening a pull request

1. `pytest sdk -q` passes, and the golden cases pass.
2. `python scripts/verify_examples.py` passes when you change the SDK or an
   example.
3. Component or capability descriptors changed: regenerate both generated
   artifacts and commit them with the source change.
   ```sh
   python scripts/generate-component-contract.py
   python scripts/generate-renderer-capability.py
   ```
4. `cd browser && npm test && npm run build` passes when you change `browser/`.
5. You changed a page, data, or runtime contract: update the matching document
   under `docs/` and the website documentation if the change is user-visible.
6. Every example README still matches the code and the expected result.

## What must not be committed

- `.venv/`, `node_modules/`, `dist/`, generated `.tgz` files, caches, and
  benchmark result JSON under `sdk/bench/results/`.
- Secrets, tokens, keys, credentials, or machine-specific absolute paths.
- Internal hosts, deployment files, private Space data, or content from a host
  plugin repository.
- Code that imports a specific host product. The SDK is framework-only; hosts
  implement the ports they need.

`scripts/check_repo_hygiene.py` enforces the tracked-file and local-link rules
in CI.

## Project boundaries

- The SDK never imports a specific host product. A host supplies Spaces,
  storage, accounts, and the mount point through the published ports.
- `sdk/` is the Python package; `browser/` is the renderer package. They share
  the runtime contract in `contracts/` and `docs/`, not a runtime dependency.
- The reference host (`python -m mcl_sdk.server`) is a minimal, single-user
  implementation. Production authentication, TLS, quotas, and durable storage
  belong to a real host.
- DOM is the default renderer. Canvas is an opt-in preview and native rendering
  is a contract spike; do not describe either as a supported default.

## Reporting

- Security issues: [SECURITY.md](SECURITY.md).
- Questions and ideas: open a GitHub Discussion or an issue using the templates.
- Conduct concerns: [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md).

## 中文贡献者

本项目以英文为主，也欢迎中文贡献。

```sh
python3.11 -m venv .venv
. .venv/bin/activate
pip install -e 'sdk[dev]'
pytest sdk -q
python scripts/verify_examples.py
```

提交前请确认：不提交 `.venv/`、`node_modules/`、`dist/`、`*.tgz`、密钥、本机
绝对路径与内网地址；SDK 不 import 任何具体宿主；示例的 README 与代码、预期
结果一致。提交即表示同意以本仓的 MIT 许可证发布贡献。
