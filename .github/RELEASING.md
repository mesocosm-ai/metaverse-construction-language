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
   npm (`NPM_TOKEN` secret). Runs in the `release` environment. This job is
   **opt-in**: it only runs when the repository variable `PUBLISH_TO_REGISTRIES`
   is `true`, so a tag on a repository without those credentials builds and
   verifies both packages and stops there instead of failing.
4. **github-release** — assembles the Release body from
   `docs/release-notes/<tag>.md` (English and Chinese, the source of truth for a
   release) and appends the matching changelog section. Runs whenever verify and
   build succeeded, whether or not `publish` ran, and attaches the built
   artifacts.

Anything that fails earlier stops the chain: a bad tag never reaches a registry.

## Cutting a release

1. Land the changes on `main` and wait for CI to pass.
2. Bump the version in **all** of these, or `check_release.py` fails:
   - `sdk/pyproject.toml`
   - `sdk/CHANGELOG.md` (add a `## x.y.z — YYYY-MM-DD` section at the top)
   - `docs/open-source-scope.md` (the version baseline table)
   - `browser/package.json` (+ `browser/package-lock.json`) when the renderer ships
3. Write the bilingual Release notes at `docs/release-notes/v<version>.md`: one
   English and one Chinese section, each covering what problem the release
   solves, what changed, both install paths, upgrade and rollback, and the known
   limitations. The Release workflow uses this file verbatim.
4. Run the checks locally:

   ```sh
   python scripts/check_release.py
   python scripts/check_repo_hygiene.py --tree-only
   python scripts/check_markdown.py
   python scripts/check_docs.py
   python scripts/check_licenses.py
   python scripts/verify_examples.py
   python -m pytest sdk -q
   cd browser && npm ci && npm test && npm run build
   python scripts/check_dist_build.py
   ./scripts/run_page_smoke.sh
   ```

5. Merge, confirm CI is green on `main`.
6. Tag and push:

   ```sh
   git tag -a v0.7.0 -m "mcl-sdk 0.7.0"
   git push origin v0.7.0
   ```

7. Watch the Release workflow. If `publish` fails after PyPI succeeded, do **not**
   re-run the whole workflow — fix forward with a patch version, or re-run only
   the failed job if the registry accepted nothing.

## Dry run

To exercise build and verification without publishing, run the workflow manually
(**Actions → Release → Run workflow**) with a tag and `publish` left `false`. That
builds, verifies, and uploads artifacts but stops before the registries.

## What blocks a merge

CI runs six jobs on every push and pull request. Each one fails on its own
concern, so a red run names the gate that broke:

| Job | Blocks on |
| :--- | :--- |
| `sdk` | Tests on Python 3.11 / 3.12 / 3.13, golden cases, generated-contract and file-icon drift, release inputs, examples, and a clean-venv install of the built wheel |
| `browser` | Tests on Node 20 / 22, build, build output that does not match `src`, and the publishable npm tarball |
| `smoke` | A compiled example page rendering through the renderer and round-tripping a click through the host |
| `docs` | Markdown structure, translation pairing, published install commands, third-party attribution and copyleft |
| `hygiene` | Tracked-tree artifacts, secrets and broken links, plus a separate scan of the pushed increment |
| `bench` | Nothing — manual dispatch only; benchmark numbers vary per runner |

The increment scan exists because the tree scan cannot say what a push
introduced. A key committed before the gate existed would keep the tree scan red
forever while the increment scan stays silent about it, and the reverse: a new
key is reported against the push that added it. Keep history fetchable
(`fetch-depth: 0` in the workflow) or the job fails loudly rather than passing
on an empty diff.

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

These are required before the first **registry** release and cannot be done from
the repository tree. As of the first tag (`v0.7.0`) none of them are configured:
the repository has no environments and no Actions secrets, so `PUBLISH_TO_REGISTRIES`
is unset and a tag builds, verifies, and releases without touching a registry.

To turn registry publishing on, do all three and then set the variable:

- **PyPI trusted publisher** — on PyPI, add a pending publisher for `mcl-sdk`
  pointing at this repository, workflow `release.yml`, environment `release`.
- **`release` environment** — create it under **Settings → Environments**. The
  workflow already targets it. Add **required reviewers** if you want a manual
  gate; without it, a tag starts publishing immediately (see the warning below).
- **npm scope and token** — confirm the `@mcl` scope is owned by the publishing
  account, then store a granular access token with publish rights as the
  `NPM_TOKEN` repository secret. Without it, the npm publish step fails and the
  PyPI publish before it may already have succeeded — check the run before
  re-tagging.
- **`PUBLISH_TO_REGISTRIES`** — set the repository variable (Settings → Secrets
  and variables → Actions → Variables) to `true`. This is the switch that makes a
  tag publish. Leave it unset and tags only build, verify, and release.
- **Branch protection on `main`** — enable once the repository is public
  (GitHub returns `403` on private repositories for the free plan): require CI,
  forbid force pushes.

> **Pushing a tag publishes when `PUBLISH_TO_REGISTRIES` is `true`.** With the
> variable set, a tag push is not a dry run: `verify` and `build` pass, then
> `publish` runs against the registries. Use the manual dispatch with
> `publish: false` to exercise the pipeline without publishing. Add required
> reviewers to the `release` environment if you want a human confirmation step
> between the tag and the registries.

## After a release

- Verify from a clean machine, not a development checkout. While
  `PUBLISH_TO_REGISTRIES` is unset, install from the Release artifacts and the
  repository, exactly as the release notes describe. Once the registries are on,
  use `pip install mcl-sdk==<version>` and
  `npm i @mcl/browser-renderer@<version>` and then run the README quick start.
- Confirm the Release artifacts and the tag report the same version, and — once
  publishing is enabled — that both registries do too.
- Record the tag, artifact links, and date in the project context.
