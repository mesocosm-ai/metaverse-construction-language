# Releasing

How a version of the MCL core SDK goes from `main` to the public registries.
This covers the two published packages and nothing else:

| Package | Registry | Source |
| :--- | :--- | :--- |
| `mcl-sdk` | PyPI | `sdk/` |
| `@mcl/browser-renderer` | npm | `browser/` |

Hosts and host plugins are released separately and are out of scope here.

## What releases automatically

Pushing a tag that matches `v<major>.<minor>.<patch>` triggers
[`.github/workflows/release.yml`](workflows/release.yml):

1. **verify** — `scripts/check_release.py --tag <tag>` confirms the version in
   `sdk/pyproject.toml` matches the tag, that `sdk/CHANGELOG.md` has a section for
   it, and that `docs/open-source-scope.md` records the same baseline. The tag
   must also be an ancestor of `origin/main`.
2. **build** — builds sdist + wheel, runs `twine check`, installs the wheel into a
   clean venv, starts the reference host **from the installed wheel**, and asserts
   the `hello` round-trip still returns `Hello, MCL from MCS`. Then builds and
   packs the renderer and asserts the npm tarball contains only `dist/`,
   `package.json`, `README.md`, and `LICENSE`.
3. **publish** — publishes to PyPI (trusted publishing, no token in the repo) and
   npm (`NPM_TOKEN` secret). Runs in the `release` environment.
4. **github-release** — extracts the changelog section for the version and creates
   the Release with the built artifacts attached.

Anything that fails earlier stops the chain: a bad tag never reaches a registry.

## Cutting a release

1. Land the changes on `main` and wait for CI to pass.
2. Bump the version in **all** of these, or `check_release.py` fails:
   - `sdk/pyproject.toml`
   - `sdk/CHANGELOG.md` (add a `## x.y.z — YYYY-MM-DD` section at the top)
   - `docs/open-source-scope.md` (the version baseline table)
   - `browser/package.json` (+ `browser/package-lock.json`) when the renderer ships
3. Run the checks locally:

   ```sh
   python scripts/check_release.py
   python scripts/check_repo_hygiene.py
   python scripts/verify_examples.py
   python -m pytest sdk -q
   cd browser && npm ci && npm test && npm run build
   ```

4. Merge, confirm CI is green on `main`.
5. Tag and push:

   ```sh
   git tag -a v0.7.0 -m "mcl-sdk 0.7.0"
   git push origin v0.7.0
   ```

6. Watch the Release workflow. If `publish` fails after PyPI succeeded, do **not**
   re-run the whole workflow — fix forward with a patch version, or re-run only
   the failed job if the registry accepted nothing.

## Dry run

To exercise build and verification without publishing, run the workflow manually
(**Actions → Release → Run workflow**) with a tag and `publish` left `false`. That
builds, verifies, and uploads artifacts but stops before the registries.

## Version skew and rollback

- **A release is broken.** Registries do not allow re-uploading the same version.
  Bump the patch version, fix, and release again. PyPI and npm allow *yanking* /
  deprecating a bad version, but never reuse a version number.
- **SDK and renderer drifted.** They must share the runtime baseline
  (`docs/open-source-scope.md`). A newer contract loaded into an older renderer is
  not supported. If they drift, release the older side first.
- **A bad tag was pushed.** Deleting a tag does not retract anything already
  published. If nothing was published yet, delete the tag and re-tag the fix:

  ```sh
  git tag -d v0.7.0
  git push origin :refs/tags/v0.7.0
  ```

- **The GitHub Release is wrong.** Release notes and attached artifacts can be
  edited or re-uploaded without touching the registries.

## One-time repository setup

These are required before the first published release and cannot be done from
the repository tree. **None of them are configured yet** (checked: the
repository has no environments and no Actions secrets), so a tag currently stops
at the `publish` job instead of publishing.

- **PyPI trusted publisher** — on PyPI, add a pending publisher for `mcl-sdk`
  pointing at this repository, workflow `release.yml`, environment `release`.
- **`release` environment** — create it under **Settings → Environments**. The
  workflow already targets it. Add **required reviewers** if you want a manual
  gate; without it, pushing a tag starts publishing immediately (see the warning
  below).
- **npm scope and token** — confirm the `@mcl` scope is owned by the publishing
  account, then store a granular access token with publish rights as the
  `NPM_TOKEN` repository secret. Without it, the npm publish step fails and the
  PyPI publish before it may already have succeeded — check the run before
  re-tagging.
- **Branch protection on `main`** — enable once the repository is public
  (GitHub returns `403` on private repositories for the free plan): require CI,
  forbid force pushes.

> **Pushing a tag publishes.** A tag push is not a dry run: `verify` and `build`
> pass, then `publish` runs against the registries. Use the manual dispatch with
> `publish: false` to exercise the pipeline without publishing. Add required
> reviewers to the `release` environment if you want a human confirmation step
> between the tag and the registries.

## After a release

- Verify from a clean machine, not a development checkout:
  `pip install mcl-sdk==<version>` and `npm i @mcl/browser-renderer@<version>`,
  then run the README quick start.
- Confirm the Release artifacts, the tag, and both registries report the same
  version.
- Record the tag, artifact links, and date in the project context.
