# Contract: release workflow (`.github/workflows/release.yml`)

## Triggers

| Trigger | Runs |
|---|---|
| `push` of a tag matching `v[0-9]+.[0-9]+.[0-9]+` | every job |
| `workflow_dispatch` with input `tag` (for example `v0.3.0`) | `verify` (with `pypi-present` instead of `pypi-absent`), `examples`, `examples-verify`, `github-release` only |

Workflow `permissions: contents: read`; `concurrency: release-<tag>`, not cancelled in progress.

## Jobs

| Job | Needs | Environment | Permissions | Does | Fails when |
|---|---|---|---|---|---|
| `verify` | – | – | read | strict tag regex; tag commit is an ancestor of `origin/main`; `tools/release_notes.py <v> --check`; on push `pypi-absent <v>`, on dispatch `pypi-present <v>` | any check fails (message names it) |
| `gates` | verify | – | read | `uses: ./.github/workflows/ci.yml` (lint, types, tests on 3.11–3.14 with coverage, migrations, docs, a11y, traceability, examples bundle check) | any CI job fails |
| `build` | verify, gates | – | read | `uv build`; both files carry exactly `<v>`; clean-venv install of the wheel prints `<v>`; upload artifact `dist` | version mismatch |
| `testpypi` | build | `testpypi` | `id-token: write` | publish `dist` to TestPyPI (`skip-existing`); smoke project with fracm from TestPyPI only (explicit index), retries ≤ 10 min | upload or smoke check fails |
| `pypi` | testpypi | `pypi` (required reviewers) | `id-token: write` | publish the same `dist` to PyPI | upload fails; rejected approval stops here |
| `examples` | verify, pypi | – | read | wait ≤ 10 min for `<v>` on the PyPI simple index; `tools/examples_bundle.py build --version <v>`; upload artifact `examples` | timeout, lock failure, validation failure |
| `examples-verify` | examples | – | read | matrix 3.11–3.14: unzip outside any checkout, `uv sync --locked`, fracm reports `<v>`; on 3.11 start the brands example and fetch its bundle | install or smoke run fails |
| `github-release` | examples-verify | – | `contents: write` | `SHA256SUMS`; notes from `tools/release_notes.py`; create or edit the release `v<v>` and upload assets with `--clobber` | `gh` fails |

## Re-runs and conditions

- A job may read `needs.<job>.outputs` only for jobs listed in its `needs`; GitHub gives an empty
  value otherwise. `build`, `testpypi`, `examples`, `examples-verify` and `github-release` all list
  `verify` for its `tag`/`version` outputs (checked by
  `test_jobs_need_every_job_whose_outputs_they_read`).
- `gates`, `build`, `testpypi`, `pypi`: `if: github.event_name == 'push'`.
- GitHub has no conditional `needs`: `examples` uses
  `if: ${{ !cancelled() && !failure() && needs.verify.result == 'success' && (needs.pypi.result == 'success' || github.event_name == 'workflow_dispatch') }}`;
  `examples-verify` and `github-release` require their predecessor's `result == 'success'` with
  the same `!cancelled() && !failure()` guard.

## CI addition (`.github/workflows/ci.yml`)

- `on:` gains `workflow_call`; `push` is limited to branches (tag pushes run CI through the
  release only).
- The concurrency group becomes `ci-${{ github.workflow }}-${{ github.event_name }}-${{ github.ref }}`,
  so a called run never shares a group with a branch run.
- New job `examples-bundle`: `uv build`, then `uv run python tools/examples_bundle.py check
  --wheel dist/*.whl` (locks, installs, imports, and smoke-runs the brands example). It
  publishes nothing.

## One-time repository setup (documented in `docs/project/releasing.md`)

- TestPyPI and PyPI trusted publishers: owner `nazrulworld`, repository
  `fhir-resource-access-control-manager`, workflow `release.yml`, environments `testpypi` and
  `pypi` respectively.
- GitHub environments `testpypi` and `pypi`, deployment branch/tag rule `v*`; `pypi` with
  required reviewers.
