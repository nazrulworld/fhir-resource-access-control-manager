# Data Model: Release Packaging (009)

No database or runtime entities. These are the artefacts a release produces and the states a
release goes through.

## Release

| Field | Rule |
|---|---|
| `tag` | `v` + `MAJOR.MINOR.PATCH` (regex `^v(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$`); the commit is on `main` |
| `version` | the tag without `v`; equals the distributions' version and `fracm.__version__` |
| `notes` | the `## [version]` section of `CHANGELOG.md`, plus the PyPI link and the checksum table |
| `pypi_url` | `https://pypi.org/project/fhir-resource-access-control-manager/<version>/` |

### Lifecycle

```text
tag pushed ─> verified ─> gates passed ─> built ─> on TestPyPI (smoke ok) ─> approved ─> on PyPI
   │            │             │             │            │                       │          │
   └ invalid ───┴── failed ───┴── failed ───┴── failed ──┴─ rejected/timeout ────┘          v
     (no run)      (nothing published anywhere)                                  examples bundled
                                                                                         │
                                                                                         v
                                                                        bundle verified (3.11–3.14)
                                                                                         │
                                                                                         v
                                                                                 GitHub release
```

- Any failure before "on PyPI" leaves PyPI and GitHub releases untouched; a TestPyPI upload may
  remain (it cannot be deleted for reuse; a re-run skips it).
- After "on PyPI", the `examples`, `examples-verify` and `github-release` steps can be re-run for the tag
  (`workflow_dispatch` or "re-run failed jobs") without another upload.

## Distribution

| Field | Rule |
|---|---|
| `sdist` | `fhir_resource_access_control_manager-<version>.tar.gz` |
| `wheel` | `fhir_resource_access_control_manager-<version>-py3-none-any.whl` |
| origin | built once by the `build` job; the same bytes go to TestPyPI, PyPI and the GitHub release |

## Examples bundle

| Field | Rule |
|---|---|
| file | `fracm-examples-<version>.zip`, one top-level folder `fracm-examples-<version>/` |
| `*.py` | every `examples/*.py` at the tag; no `__pycache__`, `*.pyc` or other generated files |
| `pyproject.toml` | name `fracm-examples`, version `<version>`, `requires-python >=3.11`, dependency `fhir-resource-access-control-manager==<version>` plus each imported third-party distribution and `uvicorn[standard]`; no `[tool.uv.sources]`, no build system (an application, `package = false`) |
| `uv.lock` | generated in the job's copy of `examples/` just before zipping, resolved for every Python version `requires-python` allows; never committed |
| `README.md` | version, install command `uv sync --locked`, per example: run command from the folder and required services or variables |

Validation (the tool stops with a message when one fails): every imported module is stdlib or
in the dependency table; no example imports `examples.` or a sibling; the lock contains
`fhir-resource-access-control-manager` at exactly `<version>`.

## GitHub release

| Field | Rule |
|---|---|
| tag / title | `v<version>` / `fracm <version>` |
| body | release notes (above) |
| assets | sdist, wheel, examples zip, `SHA256SUMS`; replaced (`--clobber`) on re-runs, never duplicated |
| created | only after the PyPI publication succeeded |
