# Public release scope

This document records what is in the public MCL core SDK repository and what is
deliberately outside it. It is the checklist for the first public release.

## Included

| Area | Contents |
| :--- | :--- |
| `sdk/` | Python package `mcl-sdk`, compiler, runtime, scheduler, host ports, and the file-backed reference host |
| `browser/` | `@mcl/browser-renderer`, the browser rendering package |
| `contracts/` | Generated component and renderer-capability contracts |
| `docs/` | Design notes, runtime contracts, migration guides, and this scope document |
| `scripts/` | Reference-host control, generated-artifact checks, examples verification, and repository hygiene |
| `examples/` | Runnable Spaces that depend only on the core SDK |
| Root files | License, notice, README (English and Chinese), contributor and community files |

The Python SDK has no third-party runtime dependencies. The browser package's
direct and transitive dependencies are listed with their licenses in
[`THIRD-PARTY.md`](../THIRD-PARTY.md).

## Excluded

- Host products and their deployment, account, subscription, and storage code.
- Host plugins and host-specific adapters; the core SDK does not import them and
  does not depend on them at runtime.
- Internal Spaces, private Space data, benchmark evidence captured from them,
  and internal planning documents.
- Credentials, tokens, keys, `.env` files, and machine-specific absolute paths.
- Generated `dist/`, `.tgz`, virtual environments, dependency directories, and
  caches.

The tracked tree is checked by `scripts/check_repo_hygiene.py`. The check covers
forbidden paths, secret-shaped strings, host-specific content, and broken local
Markdown links.

## License and contributions

- The repository is MIT licensed. The copyright line is
  `Copyright (c) 2026 Mesocosm AI contributors`.
- Contributions are accepted under the same MIT License (inbound = outbound).
  No separate CLA is required.
- Third-party components keep their own licenses; see
  [`THIRD-PARTY.md`](../THIRD-PARTY.md) and [`NOTICE`](../NOTICE).

## Version baseline

| Component | Version |
| :--- | :--- |
| `mcl-sdk` | 0.7.0 |
| `@mcl/browser-renderer` | 1.3.0 |
| Runtime contract | 2.2.0 |

The renderer loads compiled IR from the SDK. Keep the SDK and renderer on the
same baseline; do not load a newer contract into an older renderer.

## History

Before the first public release, the private history was rewritten to remove
out-of-scope host-plugin material, internal planning documents, generated
evidence containing private Space data, and machine-specific paths. Commit
hashes from the private period are therefore not stable. The current tree and
the public tags are the source of truth.

## Verification

```sh
python scripts/check_repo_hygiene.py      # tree + the pushed increment
python scripts/check_markdown.py          # fences, heading levels, tables
python scripts/check_docs.py              # translations and install commands
python scripts/check_licenses.py          # attribution and copyleft
python scripts/check_release.py
python scripts/verify_examples.py
python scripts/build_file_icons.py --check
python -m pytest sdk -q
python sdk/tests/run_golden_cases.py
cd browser && npm ci && npm test && npm run build
python scripts/check_dist_build.py        # build output matches src
./scripts/run_page_smoke.sh               # a compiled page through the renderer
```

`check_release.py` keeps the version numbers, the changelog, and this document
in agreement, so a release tag cannot point at artifacts that disagree with the
tree. The file-icon check compares asset contents against the checked-in
`SHA256SUMS` baseline, so an edited source without regenerated rasters fails CI
rather than shipping stale icons.

`check_repo_hygiene.py` scans the tracked tree on every run and, when given a
base commit, the added lines of that increment separately. That split matters:
the tree scan is a superset of committed content, but only the increment scan
can say *which push* introduced a key, and only it stays useful once a
violation is already in history.

`check_dist_build.py` compares `browser/dist` against `browser/src` after a
build. `dist/` is generated and git-ignored, so drift cannot be found by
diffing against a committed copy — but `tsc` never deletes the output of a
removed source, and `package.json` publishes the whole `dist/` directory, so an
orphaned module would ship to npm with nothing behind it. The build now clears
`dist/` first (`npm run clean`), and the check fails if an orphan reappears.

`run_page_smoke.sh` is the only test that renders a real compiled page: it
starts the reference host on a committed example Space, renders the IR the SDK
emits, clicks the page's button, and asserts the round trip through the host.
The renderer unit suite feeds hand-written IR, so it cannot catch a contract
change on its own.

The same gates run in
[`.github/workflows/ci.yml`](../.github/workflows/ci.yml) on every push and pull
request: the Python matrix (3.11 / 3.12 / 3.13), the Node matrix (20 / 22),
generated-artifact drift, the icon baseline, repository hygiene, the
publishable npm tarball, the documentation and licensing checks, and a real page
smoke test. The renderer benchmarks run on manual dispatch only, because their
numbers vary per runner and must never gate a merge. Publishing is a separate,
tag-driven workflow; the process, the one-time registry setup, and the rollback
rules are documented in [`.github/RELEASING.md`](../.github/RELEASING.md).

## GitHub settings

The repository metadata (description, homepage, topics, MIT license
recognition, default branch `main`, Discussions, Dependabot alerts, and
automated security updates) is configured for the public release.

Some settings require a public repository on the current plan:

- **Branch protection / rulesets**: enable protection for `main` after the
  visibility switch. While the repository is private, GitHub returns `403`.
- **Secret scanning and push protection**: enable both after the visibility
  switch. While the repository is private, GitHub returns `422`.

The **social preview** image is checked in at
[`assets/social-preview.png`](../assets/social-preview.png). GitHub has no
public API for uploading it; set it in the repository UI under
**Settings → General → Social preview**.
