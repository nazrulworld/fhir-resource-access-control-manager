---

description: "Task list for 009-release-packaging"
---

# Tasks: Release Packaging

**Input**: Design documents from `specs/009-release-packaging/`

**Prerequisites**:
- plan.md and spec.md (4 stories, 3 clarifications)
- research.md (R1–R12) and data-model.md
- contracts/release-workflow.md and contracts/tools-cli.md
- quickstart.md

**Tests**: required. Constitution III requires test-first work with 100% line and branch
coverage, and `tools/` is in the coverage source. Write each test task first; it MUST fail
before the implementation exists. Tool tests are offline: subprocess calls go through an
injected runner and HTTP through an injected fetcher, so no test needs uv, the network or PyPI.

**Organization**:

| Story | Topic | Priority |
|---|---|---|
| US1 | A maintainer releases a version to PyPI (TestPyPI first, then approval) | P1 |
| US2 | A developer downloads the examples for a release and runs them | P1 |
| US3 | The examples keep working in the repository; CI checks the bundle | P2 |
| US4 | A maintainer can trust what was released (notes, assets, checksums) | P3 |

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependency on unfinished tasks).
- **[Story]**: US1–US4. Paths are relative to the repository root.

## Conventions for every task

- Tools use only the standard library, are fully typed (mypy --strict, pyright strict), have
  Google-style module and function docstrings, and follow the CLI contract in
  contracts/tools-cli.md: exit 0 success, 1 a check failed, 2 invalid arguments; problems go to
  stderr. Each tool exposes `main(argv: Sequence[str] | None = None) -> int`.
- A release version is final: `^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$`; a tag is `v` plus
  that (data-model.md "Release").
- Workflow jobs follow contracts/release-workflow.md exactly: names, `needs`, environments and
  permissions. Pin third-party actions to a full release tag as `ci.yml` does
  (`actions/checkout@v4`, `astral-sh/setup-uv@v6`, `pypa/gh-action-pypi-publish@release/v1`,
  `actions/upload-artifact@v4`, `actions/download-artifact@v4`).
- Nothing the release generates is committed (clarification Q1): no `examples/pyproject.toml`
  or `examples/uv.lock` in the repository.

---

## Phase 1: Setup

- [X] T001 Add `pyyaml>=6` (and `types-PyYAML` for mypy) to the `test` dependency group in
  `pyproject.toml`; run `uv lock` so `uv.lock` stays in sync (CI uses `uv sync --locked`).
- [X] T002 [P] Create `tests/unit/tools/__init__.py` (empty) and
  `tests/unit/tools/conftest.py` with:
  - `FakeRunner`: records each command (`list[str]`, `cwd`, `env`) and returns scripted
    results (`returncode`, `stdout`, `stderr`); raises if an unexpected command is run;
  - `FakeFetcher`: maps URLs to `(status, body)` and records calls;
  - an `examples_dir` fixture that writes a small `examples/` tree into `tmp_path` (two
    examples importing `fracm`, `fastapi`, `httpx`, plus a `__pycache__/x.pyc`).
- [X] T003 [P] Add `.gitignore` entries `dist-examples/` and `release-notes.md` (release job
  outputs) so local rehearsals leave a clean tree.

---

## Phase 2: Foundational (blocks every story)

- [X] T004 Write `tests/unit/tools/test_release_notes.py` first, for `tools/release_notes.py`:
  - `section(changelog_text, "0.3.0")` returns the body under `## [0.3.0]` (with or without
    ` - YYYY-MM-DD`) up to the next `## [`, stripped; `[Unreleased]` is never returned;
  - missing section: `main(["0.3.0", "--check", "--changelog", p])` returns 1 and stderr says
    "CHANGELOG.md has no section for 0.3.0"; present: returns 0 and prints nothing;
  - invalid version (`0.3`, `v0.3.0`, `0.3.0rc1`, `01.2.3`) returns 2.
- [X] T005 Implement the section extraction, `--check` and argument handling of
  `tools/release_notes.py` (contracts/tools-cli.md). T004 must pass.
- [X] T006 Make `.github/workflows/ci.yml` callable (research R1):
  - add `workflow_call:` to `on:`, so the release runs every gate by
    `uses: ./.github/workflows/ci.yml`;
  - change `push:` to `push: { branches: ["**"] }`, so a tag push no longer starts CI on its
    own (the release runs it);
  - change the concurrency group to
    `ci-${{ github.workflow }}-${{ github.event_name }}-${{ github.ref }}`, so a run called from
    `release.yml` never shares a group with a branch run and cannot be cancelled by it.
  Behaviour of the existing jobs must not change.
- [X] T007 Write `tests/unit/tools/test_release_workflow.py` (yaml.safe_load; note PyYAML parses
  the key `on` as `True`): a helper loads `.github/workflows/<name>.yml`; this task adds the
  `ci.yml` checks only: `workflow_call` present; `push` has `branches` and no `tags`; the
  concurrency group contains `github.event_name`; every job uses `uv sync --locked`. The release
  checks are added by later tasks.

**Checkpoint**: release notes `--check` and a callable CI exist; tests green.

---

## Phase 3: User Story 1 - A maintainer releases a version to PyPI (Priority: P1) 🎯 MVP

**Goal**: pushing `vX.Y.Z` on `main` verifies, reruns CI, builds once, publishes to TestPyPI
with a smoke check, waits for approval, and publishes the same files to PyPI.

**Independent Test**: quickstart.md Scenario 5 steps 1–4 up to "0.3.0 on PyPI", plus the
negative checks of step 5 (`v0.3` starts nothing; an existing version stops in `verify`).

### Tests for User Story 1 (write first, must fail)

- [X] T008 [P] [US1] Write `tests/unit/tools/test_release_checks.py` for a new
  `tools/release_checks.py`:
  - `tag-version v0.3.0` prints `0.3.0`; `v0.3`, `0.3.0`, `v0.3.0-rc1`, `v01.2.3` exit 2;
  - `pypi-absent 0.3.0` with `FakeFetcher` (404 on
    `https://pypi.org/pypi/fhir-resource-access-control-manager/0.3.0/json`) exits 0; 200 exits
    1 with "0.3.0 is already on PyPI"; any other status exits 1 naming the status;
  - `pypi-present 0.3.0`: 200 exits 0; 404 exits 1 with "0.3.0 is not on PyPI; run the full
    release"; other statuses exit 1 naming the status;
  - `dist-version dist/ 0.3.0`: exactly one `fhir_resource_access_control_manager-0.3.0.tar.gz`
    and one `fhir_resource_access_control_manager-0.3.0-py3-none-any.whl` → 0; a `.dev`/local
    version, a missing file or an extra file → 1 naming the file;
  - `wait-index <index-url> 0.3.0 --timeout 600 --interval 20` with an injected clock and
    fetcher: succeeds as soon as the PEP 691 JSON simple page
    (`Accept: application/vnd.pypi.simple.v1+json`) lists a file with version `0.3.0`; exits 1
    with "0.3.0 not visible on <index> after 600 s" on timeout.
- [X] T009 [P] [US1] Extend `tests/unit/tools/test_release_workflow.py` with the release
  checks of contracts/release-workflow.md:
  - triggers: `push.tags == ["v[0-9]+.[0-9]+.[0-9]+"]` and `workflow_dispatch.inputs.tag`
    (required); workflow `permissions == {"contents": "read"}`; `concurrency` group contains the
    tag and `cancel-in-progress: false`;
  - jobs and `needs` exactly: `verify`; `gates` needs `verify`; `build` needs `gates`;
    `testpypi` needs `build`; `pypi` needs `testpypi`; `examples` needs `[verify, pypi]`;
    `examples-verify` needs `examples`; `github-release` needs `examples-verify`;
    `gates.uses == "./.github/workflows/ci.yml"`;
  - `testpypi.environment.name == "testpypi"`, `pypi.environment.name == "pypi"`, both with
    `permissions == {"id-token": "write", "contents": "read"}`; no other job has `id-token`;
  - the publish steps use `pypa/gh-action-pypi-publish`; TestPyPI with
    `repository-url: https://test.pypi.org/legacy/` and `skip-existing: true`; PyPI with neither;
  - `gates`, `build`, `testpypi` and `pypi` have `if: github.event_name == 'push'`
    (re-runs never upload: FR-019);
  - `examples` and `github-release` have an `if:` containing `!cancelled()`, `!failure()` and a
    `github.event_name == 'workflow_dispatch'` alternative (or their predecessor's success), so
    a re-run is not skipped because `pypi` was skipped (GitHub has no conditional `needs`);
  - every `actions/checkout` step has `fetch-depth: 0` (hatch-vcs, research R4);
  - no step references `secrets.` (FR-005, SC-005).

### Implementation for User Story 1

- [X] T010 [US1] Implement `tools/release_checks.py` (subcommands `tag-version`,
  `pypi-absent`, `pypi-present`, `dist-version`, `wait-index`; injected `fetch` and `sleep`/`clock` for tests;
  real ones use `urllib.request` with a 30 s timeout and a generic `User-Agent`
  "fracm-release-checks"). T008 must pass.
- [X] T011 [US1] Create `.github/workflows/release.yml`, jobs `verify`, `gates`, `build`,
  `testpypi`, `pypi` per contracts/release-workflow.md:
  - `verify`: checkout (`fetch-depth: 0`); resolve the tag from `github.ref_name` or the
    `workflow_dispatch` input; `release_checks.py tag-version`; `git fetch origin main` and
    `git merge-base --is-ancestor "$(git rev-list -n1 "$TAG")" origin/main` (stop with "the tag
    is not on main"); `release_notes.py <v> --check`; `release_checks.py pypi-absent <v>` on
    `push`, `release_checks.py pypi-present <v>` on `workflow_dispatch`; outputs `version` and
    `tag`.
  - `gates`: `uses: ./.github/workflows/ci.yml` (skipped on `workflow_dispatch`).
  - `build`: `uv build`; `release_checks.py dist-version dist <v>`; install the wheel into a
    fresh `uv venv` and check `python -c "import fracm; print(fracm.__version__)"` prints `<v>`;
    upload artifact `dist`.
  - `testpypi`: environment `testpypi` (url `https://test.pypi.org/p/fhir-resource-access-control-manager`);
    download `dist`; publish with `repository-url` and `skip-existing: true`; then the smoke
    check of research R6: a temporary project whose `pyproject.toml` has
    `[[tool.uv.index]] name="testpypi" url="https://test.pypi.org/simple/" explicit=true` and
    `[tool.uv.sources] fhir-resource-access-control-manager = { index = "testpypi" }`, after
    `release_checks.py wait-index https://test.pypi.org/simple/ <v>`; `uv sync`; the import
    prints `<v>`.
  - `pypi`: environment `pypi` (url `https://pypi.org/p/fhir-resource-access-control-manager`);
    download `dist`; publish. No `skip-existing` (FR-007).
  T009's checks for these jobs must pass.
- [X] T012 [US1] Verify the version derivation locally: on a scratch tag in a throwaway clone,
  `uv build` gives files named with exactly that version and `release_checks.py dist-version`
  passes; with one extra commit after the tag it fails (`.devN`). Record the commands in
  quickstart.md Scenario 6 (add it).

**Checkpoint**: US1 is shippable: a tag reaches PyPI through TestPyPI and an approval.

---

## Phase 4: User Story 2 - A developer downloads the examples and runs them (Priority: P1)

**Goal**: each release attaches `fracm-examples-X.Y.Z.zip` with the examples, a pinned
`pyproject.toml`, a `uv.lock` generated just before zipping, and a README.

**Independent Test**: quickstart.md Scenario 3 on a machine without the repository:
`uv sync --locked` succeeds, fracm reports `X.Y.Z`, the brands example answers.

### Tests for User Story 2 (write first, must fail)

- [X] T013 [P] [US2] Write `tests/unit/tools/test_examples_bundle.py` (part 1, pure functions)
  for `tools/examples_bundle.py`:
  - `discover_imports(paths)` returns top-level module names, including imports inside
    `if TYPE_CHECKING:` and functions; ignores relative imports;
  - `third_party(modules)` drops `sys.stdlib_module_names` and `__future__`;
  - `distributions_for(modules)` maps with the table (`fracm` →
    `fhir-resource-access-control-manager`, `fastapi`, `httpx`, `joserfc`, `pydantic`,
    `starlette`, `uvicorn`, `sqlalchemy`, `asyncpg`, `jinja2`) and fails with "add <module> to
    the examples dependency table" for an unknown module;
  - an example importing `examples.x` or a sibling example module fails with a message naming
    the file (research R8);
  - `render_pyproject("0.3.0", dists)` produces TOML (check with `tomllib`) with
    `project.name == "fracm-examples"`, `project.version == "0.3.0"`,
    `requires-python == ">=3.11"`, dependencies sorted and containing exactly
    `fhir-resource-access-control-manager==0.3.0` and `uvicorn[standard]`, other
    distributions unpinned, `tool.uv.package == false`, and no `tool.uv.sources`;
  - `render_readme("0.3.0", examples)` names the version and `uv sync --locked`. For each
    example it reuses the docstring's `Run it::` block (up to the next paragraph that is not
    indented), rewriting `examples.<name>:app` to `<name>:app`, so required services such as
    `docker run … postgres:17` appear; without such a block it falls back to a generated run
    line (`uv run uvicorn <name>:app --port 8000` for modules defining `app`,
    `uv run python <name>.py` otherwise) plus the environment variables it reads
    (`os.environ[...]`/`os.environ.get(...)` found by `ast`). Test both paths, the first with a
    docstring mentioning `postgres:17`;
  - `write_zip(folder, target)` is deterministic: two runs give identical bytes (sorted
    entries, fixed 1980-01-01 timestamps, fixed permissions); entries sit under
    `fracm-examples-0.3.0/`; `__pycache__` and `*.pyc` are excluded.
- [X] T014 [P] [US2] In `tests/unit/tools/test_examples_bundle.py` (part 2, `build` with
  `FakeRunner`): `main(["build", "--version", "0.3.0", "--examples", d, "--out", o])`
  - copies the examples, writes `pyproject.toml` and `README.md`, runs exactly
    `["uv", "lock"]` with `cwd` the bundle folder and without `UV_FIND_LINKS`;
  - after the fake lock writes a `uv.lock` naming `fhir-resource-access-control-manager`
    `version = "0.3.0"`, writes `o/fracm-examples-0.3.0.zip` and prints its path; exit 0;
  - a lock pinning another version, a failing `uv lock` (stderr relayed) or an invalid version
    exit 1/1/2.

### Implementation for User Story 2

- [X] T015 [US2] Implement `tools/examples_bundle.py` (`build` subcommand and the functions of
  T013; the runner defaults to `subprocess.run(..., check=False, capture_output=True,
  text=True)`). T013 and T014 must pass. Data-model.md "Examples bundle" rules, verbatim:
  "`pyproject.toml` | name `fracm-examples`, version `<version>`, `requires-python >=3.11`,
  dependency `fhir-resource-access-control-manager==<version>` plus each imported third-party
  distribution and `uvicorn[standard]`; no `[tool.uv.sources]`, no build system (an
  application, `package = false`)".
- [X] T016 [US2] Add the `examples` job to `.github/workflows/release.yml`:
  `needs: [verify, pypi]` and
  `if: ${{ !cancelled() && !failure() && needs.verify.result == 'success' && (needs.pypi.result == 'success' || github.event_name == 'workflow_dispatch') }}`
  (on a dispatch `verify` has already checked the version is on PyPI). Steps: checkout the tag;
  `release_checks.py wait-index https://pypi.org/simple/ <v> --timeout 600`;
  `examples_bundle.py build --version <v> --out dist-examples`; upload artifact `examples`.
  Extend T009 with: `examples` needs `verify` and `pypi`, has that `if:`, has no `id-token`, and
  runs both commands.
- [X] T016a [US2] Add the `examples-verify` job to `.github/workflows/release.yml` (SC-003,
  US2 scenarios 3 and 4): `needs: examples`, the same `!cancelled() && !failure()` guard on
  `needs.examples.result == 'success'`, matrix `python-version: ["3.11", "3.12", "3.13",
  "3.14"]`. Steps: download the `examples` artifact; unzip it into `$RUNNER_TEMP` (outside any
  checkout); `uv sync --locked --python ${{ matrix.python-version }}`; check
  `uv run python -c "import fracm; print(fracm.__version__)"` prints `<v>`. On 3.11 only, start
  `uv run uvicorn brands_server:app --port 8000` in the background, poll
  `http://localhost:8000/brands/good-health.json` for up to 30 s, require a 200 containing
  `"resourceType":"Bundle"`, then stop the server. Extend T009 with the matrix, `needs`, and
  that this job does not check out the repository.
- [X] T017 [US2] Add a "From a release download" paragraph to the module docstring of each
  example (`examples/*.py`) with the run command from the unpacked folder, next to the existing
  repository command, and make sure every example has a `Run it::` block naming the services
  and variables it needs (used by the bundle README); doc includes stay valid.

**Checkpoint**: US1 plus US2 deliver the user's request: PyPI release and runnable examples zip.

---

## Phase 5: User Story 3 - The examples keep working in the repository (Priority: P2)

**Goal**: contributors keep running examples against the source tree, and CI catches an
undeclared example dependency before any release.

**Independent Test**: `uv build && uv run python tools/examples_bundle.py check --wheel
dist/*.whl` exits 0; adding `import requests` to an example makes it exit 1.

### Tests for User Story 3 (write first, must fail)

- [X] T018 [P] [US3] In `tests/unit/tools/test_examples_bundle.py` (part 3, `check` with
  `FakeRunner`): `main(["check", "--wheel", "dist/fhir_resource_access_control_manager-0.4.0.dev3-py3-none-any.whl"])`
  builds the folder in a temporary directory with the version taken from the wheel name
  (`0.4.0.dev3`, accepted only in `check`), runs `uv lock` with `UV_FIND_LINKS` set to the
  wheel's folder, then `uv sync --locked`, then `uv run python -c "import <m>; ..."` for every
  third-party module, then the brands smoke run (start `uv run uvicorn brands_server:app` on a
  free port, poll `/brands/good-health.json` up to 30 s, require 200 and
  `"resourceType":"Bundle"`, terminate the process; the process start and HTTP probe are
  injected so the test stays offline); any failure exits 1 and the server is always stopped;
  nothing is written outside the temporary directory (assert the examples folder is
  unchanged).
- [X] T019 [P] [US3] Extend `tests/unit/tools/test_release_workflow.py`: `ci.yml` has a job
  `examples-bundle` that runs `uv build` and `tools/examples_bundle.py check --wheel`, with
  `permissions` not widened.

### Implementation for User Story 3

- [X] T020 [US3] Implement the `check` subcommand in `tools/examples_bundle.py`, including the
  brands smoke run with a free port and guaranteed termination. T018 must pass.
- [X] T021 [US3] Add the `examples-bundle` job to `.github/workflows/ci.yml` (ubuntu-latest,
  Python 3.11, `uv sync --locked --all-groups`, `uv build`,
  `uv run python tools/examples_bundle.py check --wheel dist/*.whl`). T019 must pass.
- [X] T022 [US3] Run the real check locally (`uv build` then the `check` command) and fix any
  undeclared import it reports in the dependency table; confirm `git status` shows no
  `examples/pyproject.toml` or `examples/uv.lock`, and that the existing example tests
  (`tests/e2e/test_*example*.py`, `tests/http/test_example_app.py`) and the docs build still
  pass (FR-015).

---

## Phase 6: User Story 4 - A maintainer can trust what was released (Priority: P3)

**Goal**: the GitHub release carries the changelog notes, a PyPI link, the sdist, wheel and
examples zip, and `SHA256SUMS`; re-runs replace assets.

**Independent Test**: inspect a release: notes equal the changelog section; `sha256sum -c
SHA256SUMS` passes on the downloaded assets; re-running leaves one copy of each asset.

### Tests for User Story 4 (write first, must fail)

- [X] T023 [P] [US4] Extend `tests/unit/tools/test_release_notes.py`:
  `main(["0.3.0", "--changelog", p, "--assets", a, b, "--sums", s])` prints the section, then
  "PyPI: https://pypi.org/project/fhir-resource-access-control-manager/0.3.0/", then a
  "Files" table (name, SHA-256) sorted by name; `s` holds `"<sha256>  <name>\n"` lines in the
  same order (`sha256sum -c` format); a missing asset exits 1.
- [X] T024 [P] [US4] Extend `tests/unit/tools/test_release_workflow.py`: `github-release` needs
  `examples-verify`, has an `if:` with `!cancelled()`, `!failure()` and
  `needs.examples-verify.result == 'success'`, has `permissions == {"contents": "write"}`, downloads the `dist` and `examples`
  artifacts, runs `release_notes.py` with `--assets` and `--sums`, and uses `gh release create`
  with `--verify-tag` when the release does not exist, else `gh release edit` and
  `gh release upload --clobber`.

### Implementation for User Story 4

- [X] T025 [US4] Implement `--assets` and `--sums` in `tools/release_notes.py`. T023 must pass.
- [X] T026 [US4] Add the `github-release` job to `.github/workflows/release.yml` (research R10):
  `needs: examples-verify` with
  `if: ${{ !cancelled() && !failure() && needs.examples-verify.result == 'success' }}`;
  `GH_TOKEN: ${{ github.token }}`; if `gh release view "$TAG"` succeeds, `gh release edit
  "$TAG" --notes-file release-notes.md` and `gh release upload "$TAG" <files> --clobber`; else
  `gh release create "$TAG" --verify-tag --title "fracm <v>" --notes-file release-notes.md
  <files>`. Files: `dist/*`, `dist-examples/*.zip`, `SHA256SUMS`. T024 must pass.

---

## Phase 7: Polish & Cross-Cutting

- [X] T027 [P] Write `docs/project/releasing.md` (FR-020) with front matter `myst.html_meta.description`
  like the other project pages. Cover:
  - one-time setup: TestPyPI and PyPI trusted publishers (owner, repository, workflow
    `release.yml`, environments `testpypi`/`pypi`), the two GitHub environments with the `v*`
    deployment rule and required reviewers on `pypi`;
  - cutting a release: rename `[Unreleased]` to `[X.Y.Z] - YYYY-MM-DD`, merge to `main`, tag
    `vX.Y.Z`, push, approve;
  - what each job checks and how failures stop the release;
  - re-running (`workflow_dispatch` with `tag`, or "re-run failed jobs") and what is never
    repeated;
  - the examples bundle and how to run it.
  Add it to the toctree in `docs/project/index.md`.
- [X] T028 [P] In `docs/getting-started/installation.md`, add a short "Examples" paragraph
  linking the GitHub releases page and the bundle's `uv sync --locked` command.
- [X] T029 [P] Add a `CHANGELOG.md` *Added* entry under `[Unreleased]`: automated releases to
  PyPI (TestPyPI rehearsal, approval, Trusted Publishing) and the downloadable examples bundle
  pinned to each release.
- [X] T030 Run every gate: `ruff check`, `ruff format --check`, `mypy`, `pyright`, `pytest`
  (100% coverage, including `tools/`), `tools/traceability.py --check`,
  `make -C docs html doctest`, and the real `examples_bundle.py check` from T022. Then append
  "Implementation Notes" to this file: deviations, and the manual steps still pending
  (trusted-publisher registration, environments, first real release).

---

## Dependencies & Execution Order

- Setup (T001–T003) → Foundational (T004–T007) → stories. T005 needs T004; T007 needs T001 and
  T006.
- **US1** (T008–T012): T010 needs T008; T011 needs T005, T006, T009, T010.
- **US2** (T013–T017): T015 needs T013 and T014; T016 needs T011 and T015 (same workflow file);
  T016a needs T016.
- **US3** (T018–T022): T020 needs T015 (same tool file) and T018; T021 needs T019 (it edits
  `ci.yml` after T006). Independent of US1's workflow.
- **US4** (T023–T026): T025 needs T005 and T023; T026 needs T016a and T024.
- Polish after the stories it documents; T030 last.

## Parallel Opportunities

- Setup: T002 and T003 together, after T001.
- US1 tests T008 and T009 together. US2 tests T013 and T014 together. US3 tests T018 and T019
  together. US4 tests T023 and T024 together.
- US3 (T018–T022) can run alongside US1 and US2 once T015 exists; mind `ci.yml` (T006, T021) and
  `tools/examples_bundle.py` (T015, T020): edit in task order.
- Polish T027, T028 and T029 together.

### Example: User Story 1

```text
T008 release_checks tests ┐
T009 workflow tests       ┘─ in parallel → T010 release_checks → T011 release.yml → T012 local version check
```

## Implementation Strategy

1. **MVP** = Setup + Foundational + US1: tags publish to PyPI through TestPyPI and an approval.
2. **US2** next: the examples zip, which is the user's main request. Without US4 it is
   uploaded as a workflow artifact; it reaches the release page with US4.
3. **US3**: the CI check keeps the bundle buildable between releases.
4. **US4**: the GitHub release with notes, assets and checksums.
5. **Polish**: docs, changelog, gates.

---

## Implementation Notes

All 31 tasks are done. Gates run locally: ruff (check and format), mypy --strict, pyright
strict, pytest (6,063 passed, 100% line and branch coverage including `tools/`), traceability
(`--check`, matrices unchanged), `make -C docs html doctest` with warnings as errors, and the
real `tools/examples_bundle.py check` against a freshly built wheel (lock, `uv sync --locked`,
imports and the brands smoke run pass in about 3 s).

### Deviations

- **`release_checks.py download-dist`** (not in the plan): on a `workflow_dispatch` re-run there
  is no `dist` artifact, so the `github-release` job downloads the published sdist and wheel
  from PyPI and checks each SHA-256 against PyPI's digest before re-attaching them (FR-018,
  FR-019). Covered by tests and added to contracts/tools-cli.md.
- **`dist-version` ignores hidden files**: `uv build` writes `dist/.gitignore` (found in T012).
- **Tool calls in the workflow use `uv run --no-project python tools/...`**, so the
  interpreter is the one `setup-uv` installed, not whatever `python` the runner has.
- **Bundle README**: besides the `Run it::` block, the text before `Run it::` on its line is
  kept (for example "Start ``smart_server.py`` first."). The client examples' docstrings now
  use `Run it::`, and every example has a "From a release download" paragraph.
- **`examples-verify` and `testpypi` also need `verify`** (for its outputs); the order of the
  contract is unchanged.

### Not verified here

- **actionlint** could not be run in this environment; the workflows are checked by
  `tests/unit/tools/test_release_workflow.py` against the contract, not by a schema linter.
- **The release workflow itself** has not run: it needs the one-time setup in
  `docs/project/releasing.md` (TestPyPI and PyPI trusted publishers, the `testpypi` and `pypi`
  environments) and a first tag. `examples_bundle.py build` locks against PyPI and so needs a
  published version; its logic is tested with a fake runner, and the same steps run for real in
  `check` mode.
- Whether a reusable workflow's top-level `concurrency` behaves as expected when called from
  `release.yml` will only show on the first release run.

## Phase 8: Convergence

- [X] T031 Update the `build` row of `specs/009-release-packaging/contracts/release-workflow.md` to `needs: verify, gates` (the job reads `needs.verify.outputs.version`; GitHub exposes only listed jobs' outputs), matching `.github/workflows/release.yml` and `test_jobs_need_every_job_whose_outputs_they_read` per plan: contracts/release-workflow.md (contradicts)
