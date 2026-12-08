---
myst:
  html_meta:
    description: "How fracm is released: TestPyPI rehearsal, approval, PyPI through Trusted Publishing, and the examples bundle attached to each GitHub release."
---
# Releasing

Releases are automated by `.github/workflows/release.yml`. A maintainer pushes a version tag
and approves one deployment; the workflow does everything else. No PyPI token exists anywhere:
both indexes trust the workflow through OpenID Connect (Trusted Publishing).

## One-time setup

1. **GitHub environments** (repository *Settings → Environments*):
   - `testpypi`: deployment rule "Selected branches and tags", tag pattern `v*`; no reviewers.
   - `pypi`: the same tag rule, and **required reviewers** (the maintainers allowed to release).
2. **Trusted publishers**, on <https://test.pypi.org> and on <https://pypi.org> (for the first
   release, as a *pending* publisher of `fhir-resource-access-control-manager`):
   - owner `nazrulworld`, repository `fhir-resource-access-control-manager`;
   - workflow `release.yml`;
   - environment `testpypi` on TestPyPI and `pypi` on PyPI.

## Cutting a release

1. In `CHANGELOG.md`, rename `## [Unreleased]` to `## [X.Y.Z] - YYYY-MM-DD` (and start a new
   empty `[Unreleased]` section). Merge to `main`.
2. Tag the merge commit on `main` and push the tag:

   ```bash
   git tag vX.Y.Z
   git push origin vX.Y.Z
   ```

3. Watch the *Release* workflow. Once TestPyPI has the version and it installs, the `pypi` job
   waits: approve the deployment.
4. When the workflow finishes, the GitHub release `vX.Y.Z` holds the release notes (the changelog
   section), the source distribution, the wheel, `fracm-examples-X.Y.Z.zip` and `SHA256SUMS`.

## What each job checks

| Job | Stops the release when |
|---|---|
| `verify` | the tag is not `vMAJOR.MINOR.PATCH`, is not on `main`, the changelog has no `[X.Y.Z]` section, or the version is already on PyPI |
| `gates` | any CI job fails (it runs `ci.yml`: lint, types, tests on every Python version with the coverage gate, migrations, docs, accessibility, traceability, the examples bundle check) |
| `build` | the built files or the installed package do not carry exactly the tag's version |
| `testpypi` | the upload fails, or the version does not install from TestPyPI |
| `pypi` | the approval is rejected, or the upload fails |
| `examples` | PyPI does not list the version within 10 minutes, or the bundle cannot be locked |
| `examples-verify` | the bundle does not install with `uv sync --locked` on Python 3.11–3.14, or the brands example does not answer |
| `github-release` | the release cannot be created or updated |

Nothing is published to PyPI before every check up to `testpypi` has passed, and the GitHub
release is created only after the PyPI publication.

## Re-running

- **A job failed after the PyPI publication** (for example PyPI was slow to list the version):
  use *Re-run failed jobs*, or run the *Release* workflow manually (*Run workflow*) with
  `tag = vX.Y.Z`. A manual run checks that the version is on PyPI, then rebuilds the examples
  bundle and replaces the release's attachments. It never uploads to an index.
- **A version cannot be published twice.** If something is wrong after the PyPI upload, release
  a new patch version.
- A TestPyPI upload from a failed attempt stays; the next attempt skips it and still checks it.

## The examples bundle

`fracm-examples-X.Y.Z.zip` contains `examples/*.py`, a `pyproject.toml` pinning
`fhir-resource-access-control-manager==X.Y.Z`, a `uv.lock` generated during the release, and a
README with each example's run commands. Users run `uv sync --locked` in the unpacked folder.
Nothing of this is committed: `tools/examples_bundle.py build` creates it in the workflow, and
`tools/examples_bundle.py check` runs on every CI build against the local wheel, so a missing
example dependency is caught before a release. A new third-party import in an example must be
added to `MODULE_DISTRIBUTIONS` in that tool.
