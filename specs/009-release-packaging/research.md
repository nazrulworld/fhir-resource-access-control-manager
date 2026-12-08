# Research: Release Packaging (009)

There are no open NEEDS CLARIFICATION items. Spec clarifications Q1–Q3 fixed the lock-file
location, the trigger and the approval gate. Findings below are from the existing repository
(`ci.yml`, `docs.yml`, `pyproject.toml`, `tools/`), uv 0.13 and PyPI/GitHub documentation.

## R1. Workflow layout: one release workflow that reuses CI

- **Decision**: a new `.github/workflows/release.yml`, triggered by `push` of tags matching
  `v[0-9]+.[0-9]+.[0-9]+` and by `workflow_dispatch` with a `tag` input (re-runs of the
  examples and GitHub-release steps only). Jobs, in order:
  1. `verify`: tag format, tag commit on `main`, changelog section, version not yet on PyPI.
  2. `gates`: `uses: ./.github/workflows/ci.yml` (CI becomes callable with `workflow_call`).
  3. `build`: `uv build` once; check the version; upload `dist/` as an artifact.
  4. `testpypi`: environment `testpypi`; publish with `skip-existing`; smoke-install.
  5. `pypi`: environment `pypi` (required reviewers); publish the same `dist/`.
  6. `examples`: wait until PyPI serves the version, build the examples bundle.
  7. `examples-verify`: on Python 3.11–3.14, install the unzipped bundle with
     `uv sync --locked`; on 3.11, smoke-run the brands example.
  8. `github-release`: create or update the GitHub release, attach every file and checksums.
- **Rationale**: reusing `ci.yml` keeps one definition of the quality gates (FR-002); building
  once and passing the artifact guarantees TestPyPI and PyPI get identical files (FR-004).
  Separate jobs make GitHub's "re-run failed jobs" naturally idempotent: a failed `examples` job
  re-runs without re-running `pypi` (FR-014, FR-019).
- **Alternatives**: one long job (no per-step environments, re-runs repeat the upload);
  duplicating the CI steps in the release workflow (two definitions drift).

## R2. PyPI and TestPyPI publication: Trusted Publishing

- **Decision**: `pypa/gh-action-pypi-publish` with `id-token: write` on the two publish jobs
  only, each bound to its GitHub environment (`testpypi`, `pypi`). TestPyPI uses
  `repository-url: https://test.pypi.org/legacy/` and `skip-existing: true`; PyPI does not skip.
  The action's default attestations stay on.
- **Rationale**: the constitution forbids long-lived tokens (FR-005); environment-scoped trusted
  publishers limit uploads to this workflow and environment (FR-006).
- **Alternatives**: API tokens in secrets (forbidden); `uv publish --trusted-publishing` (works,
  but the PyPA action is the documented reference and produces attestations).

## R3. "Version already on PyPI" check

- **Decision**: `verify` queries `https://pypi.org/pypi/fhir-resource-access-control-manager/<v>/json`;
  HTTP 200 stops the release with a message, 404 continues (FR-007). A `workflow_dispatch`
  re-run uses `pypi-present` instead, because it never uploads and needs the version to exist.
- **Rationale**: failing before the gates saves a full CI run; PyPI would also reject the upload,
  but late and with a less clear message.

## R4. Version consistency

- **Decision**: hatch-vcs derives the version from the tag. `build` checks that both file names in
  `dist/` carry exactly the tag's version (no `.dev`/local part), and that installing the wheel
  in a clean environment reports `fracm.__version__ == <version>` (FR-003, SC-004).
- **Rationale**: a shallow checkout or an extra commit would make hatch-vcs produce a `.devN`
  version; the check turns that into a hard stop. Checkouts use `fetch-depth: 0`.

## R5. Tag on `main`

- **Decision**: `git merge-base --is-ancestor "$GITHUB_SHA" origin/main` after fetching `main`;
  failure stops the release (FR-001).

## R6. TestPyPI smoke check without dependency confusion

- **Decision**: a throwaway project in a temporary folder, `requires-python >=3.11`, depending on
  `fhir-resource-access-control-manager==<v>` with
  `[[tool.uv.index]] name = "testpypi", url = "https://test.pypi.org/simple/", explicit = true`
  and `[tool.uv.sources] fhir-resource-access-control-manager = { index = "testpypi" }`. Then
  `uv sync` and `uv run python -c "import fracm; print(fracm.__version__)"` must print `<v>`.
  The check retries for up to 10 minutes while TestPyPI's index catches up.
- **Rationale**: only fracm comes from TestPyPI; all its dependencies come from PyPI, so a
  look-alike package on TestPyPI cannot be installed (`--extra-index-url` would allow that).

## R7. Waiting for the PyPI index

- **Decision**: before locking the examples, poll
  `https://pypi.org/simple/fhir-resource-access-control-manager/` (the PEP 691 JSON simple page,
  `Accept: application/vnd.pypi.simple.v1+json`) until the version is listed, every 20 s for up to 10 minutes, then lock with `uv lock --refresh-package
  fhir-resource-access-control-manager`. On timeout the job fails with a message; re-running the
  job later produces the bundle without republishing (FR-014).

## R8. Building the examples bundle: one tested tool

- **Decision**: `tools/examples_bundle.py`, with two modes:
  - `build --version X.Y.Z --out dist-examples/`: copies `examples/*.py` (no caches), writes
    `pyproject.toml` (name `fracm-examples`, `requires-python >=3.11`, dependencies:
    `fhir-resource-access-control-manager==X.Y.Z`, every directly imported third-party
    distribution unpinned, and `uvicorn[standard]`), writes `README.md` from a template, runs
    `uv lock` in that folder, and zips it as `fracm-examples-X.Y.Z.zip` with a top-level folder
    `fracm-examples-X.Y.Z/`.
  - `check --wheel dist/<wheel>`: CI mode (FR-016). It does the same against the local wheel
    (`UV_FIND_LINKS=dist`, version from the wheel name), then `uv sync --locked` and imports
    every example module's dependencies, so an undeclared import fails CI. Nothing is
    published.
  - Import discovery uses `ast` over `examples/*.py` (top-level imports, including those under
    `if TYPE_CHECKING`), filtered by `sys.stdlib_module_names`, mapped to distributions by a
    small explicit table (`fracm` → `fhir-resource-access-control-manager`, `joserfc` →
    `joserfc`, …). An unknown module fails with "add it to the examples dependency table".
- **Rationale**: a Python tool is unit-testable under the project's 100% coverage gate, which
  already covers `tools/` (FR-015, FR-016); the workflow stays thin. The lock is generated in
  the job's working copy and never committed (clarification Q1, FR-014a). uv resolves for every
  Python version allowed by `requires-python`, so one lock serves 3.11 and later (FR-012).
- **Alternatives**: a committed `examples/pyproject.toml` (rejected in Q1); shell steps in YAML
  (untestable); vendoring wheels into the zip (large, and not what was asked).
- **Run commands from the unpacked folder**: no example imports another (checked); the module
  docstrings say `uv run uvicorn examples.<name>:app` from the repository root. The bundle's
  README instead gives `uv run uvicorn <name>:app` from inside the unpacked folder, and
  `uv run python <name>.py` for the client examples. The tool fails if an example imports
  `examples.` or a sibling module, so these commands stay valid (FR-013).

## R9. Changelog section and release notes

- **Decision**: `tools/release_notes.py <version>` prints the `## [X.Y.Z]` section of
  `CHANGELOG.md` (Keep a Changelog), followed by the PyPI link and a "Files" table with SHA-256
  checksums of the attachments (computed by the `github-release` job). Exit 1 with a message
  when the section is missing; `verify` calls it first (FR-008, FR-017, FR-018). Maintainers
  rename `[Unreleased]` to the version before tagging (documented).

## R10. GitHub release creation and idempotent re-runs

- **Decision**: the `github-release` job (permission `contents: write`) uses the preinstalled
  `gh` CLI: `gh release view vX` decides between `gh release create vX --verify-tag
  --title "fracm X" --notes-file notes.md <files>` and
  `gh release edit vX --notes-file notes.md` + `gh release upload vX <files> --clobber`.
  Attached: the sdist, the wheel, the examples zip and `SHA256SUMS` (FR-017–FR-019).
- **Rationale**: `--clobber` replaces attachments on re-runs instead of duplicating them;
  `--verify-tag` refuses to create a tag.

## R11. Permissions and environments

- **Decision**: workflow-level `permissions: contents: read`; `id-token: write` only on
  `testpypi` and `pypi`; `contents: write` only on `github-release`. The `pypi` environment has
  required reviewers and a deployment rule limited to `v*` tags; `testpypi` has the same tag
  rule but no reviewers.

## R12. Documentation

- **Decision**: `docs/project/releasing.md` (maintainer guide: one-time trusted-publisher and
  environment setup on TestPyPI and PyPI, cutting a release, approving, verifying, re-running).
  The getting-started installation page links the examples download. `CHANGELOG.md` gets an
  entry (FR-020).
