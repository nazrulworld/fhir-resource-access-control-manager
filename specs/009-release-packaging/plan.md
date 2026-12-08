# Implementation Plan: Release Packaging

**Branch**: `009-release-packaging` | **Date**: 2026-12-08 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/009-release-packaging/spec.md`

## Summary

Pushing a `vX.Y.Z` tag on `main` starts `.github/workflows/release.yml`. The workflow:

1. verifies the tag, the changelog section and that the version is new on PyPI;
2. reruns all of CI by calling `ci.yml`;
3. builds the sdist and wheel once and checks their version;
4. publishes them to TestPyPI and smoke-installs from there;
5. waits for a maintainer's approval, then publishes the same files to PyPI with Trusted
   Publishing;
6. builds `fracm-examples-X.Y.Z.zip`: the examples plus a generated `pyproject.toml` pinned to
   `fhir-resource-access-control-manager==X.Y.Z` and a fresh `uv.lock`;
7. creates the GitHub release with the changelog notes, the distributions, the zip and
   `SHA256SUMS`.

The examples logic lives in a tested tool, `tools/examples_bundle.py`. CI runs it in `check`
mode against the local wheel on every push. Release notes come from `tools/release_notes.py`.
Nothing generated is committed. Approach: [research.md](research.md) R1–R12.

## Technical Context

| Field | Value |
|---|---|
| Language/Version | Python ≥ 3.11 for the tools; GitHub Actions YAML |
| Primary Dependencies | Existing: uv (setup-uv), hatchling and hatch-vcs, `pypa/gh-action-pypi-publish`, the `gh` CLI on runners. Tools use only the standard library (`ast`, `zipfile`, `hashlib`, `subprocess`, `urllib`). **No new runtime dependencies** |
| Storage | N/A (artifacts between jobs; nothing committed) |
| Testing | pytest: unit tests for both tools with an injected command runner and fake HTTP, so they run offline and are hermetic. A workflow-lint test parses `release.yml`/`ci.yml` (PyYAML, today only a transitive docs dependency, is declared in the `test` group) and checks triggers, `needs`, environments and permissions against the contract. The real `uv lock` against the local wheel runs in CI (`examples-bundle` job) |
| Target Platform | GitHub-hosted `ubuntu-latest` runners; bundle consumers on any OS with uv |
| Project Type | Library repository: release automation and tooling |
| Performance Goals | Release up to the approval within the CI time (~15 min); PyPI index wait ≤ 10 min; bundle install < 5 min (SC-002) |
| Constraints | Trusted Publishing only (constitution); least-privilege permissions per job; deterministic zip; idempotent re-runs; nothing committed by the release |
| Scale/Scope | 2 workflows (1 new, 1 extended), 3 tools (~500 lines), tests, 1 docs page, CHANGELOG |

There are no NEEDS CLARIFICATION items (spec clarifications Q1–Q3; research R1–R12).

## Constitution Check

*GATE: checked before Phase 0 and re-checked after Phase 1.*

| Principle / Section | Gate | Pre | Post |
|---|---|---|---|
| I. Spec conformance | Not affected; no SMART behaviour changes | ✅ | ✅ |
| II. Library, not application | The examples stay examples. The bundle is a separate application project and is not part of the library | ✅ | ✅ |
| III. Test-first, 100% coverage | `tools/` is in the coverage source: both tools get tests first (offline, injected runner); workflow contract test | ✅ | ✅ |
| IV. Strict typing | Tools are fully annotated; mypy/pyright already include `tools/` | ✅ | ✅ |
| V. Secure by default | No secrets: OIDC Trusted Publishing; `id-token: write` only on the two publish jobs; `contents: write` only on the release job; required reviewers on `pypi`; TestPyPI smoke uses an explicit index for fracm only (no dependency confusion) | ✅ | ✅ |
| VI. Documented Python | Google-style docstrings on the tools; `docs/project/releasing.md`; docs build passes | ✅ | ✅ |
| VII. SemVer & public API | Versions from git tags (hatch-vcs) as required; CHANGELOG entry; tags `vMAJOR.MINOR.PATCH` | ✅ | ✅ |
| Tech constraints: CI/CD | "Releases publish to PyPI through Trusted Publishing (OIDC). Long-lived API tokens are not allowed": implemented exactly | ✅ | ✅ |
| Workflow gates | The release reruns every mergeable gate via `ci.yml` before any upload | ✅ | ✅ |

There are no violations, so Complexity Tracking is empty.

## Project Structure

### Documentation (this feature)

```text
specs/009-release-packaging/
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/
│   ├── release-workflow.md
│   └── tools-cli.md
├── checklists/requirements.md
└── tasks.md              # /speckit-tasks
```

### Source Code (repository root)

```text
.github/workflows/
├── release.yml                # NEW: verify → gates → build → testpypi → pypi → examples → examples-verify → github-release
└── ci.yml                     # + workflow_call, + examples-bundle job

tools/
├── examples_bundle.py         # NEW: build / check the examples bundle
├── release_checks.py          # NEW: tag/version checks, PyPI presence, index wait
└── release_notes.py           # NEW: changelog section, checksums, SHA256SUMS

tests/unit/tools/
├── test_examples_bundle.py    # NEW
├── test_release_checks.py     # NEW
├── test_release_notes.py      # NEW
└── test_release_workflow.py   # NEW: workflows match contracts/release-workflow.md

examples/                      # unchanged sources; docstrings gain "from the bundle" run lines
docs/project/releasing.md      # NEW maintainer guide; docs/project/index.md links it
docs/getting-started/installation.md   # link to the examples download
CHANGELOG.md
```

**Structure Decision**: release logic sits in `tools/`, next to `docs_publish.py` and
`traceability.py`, so it is typed, tested and covered by the existing gates. The workflows only
orchestrate. `examples/` gets no `pyproject.toml` or `uv.lock` in the repository
(clarification Q1).

## Complexity Tracking

No constitution violations.
