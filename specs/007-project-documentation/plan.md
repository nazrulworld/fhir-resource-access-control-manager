# Implementation Plan: Project Documentation Site

**Branch**: `007-project-documentation` | **Date**: 2026-12-04 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/007-project-documentation/spec.md`

## Summary

Publish an organised, versioned documentation site for fracm on GitHub Pages. The site is built
with Sphinx + MyST (Markdown) and the pydata-sphinx-theme, follows the information architecture
of the fhir.resources docs (Home, Getting started, Guides, Reference, Conformance & security,
Project), generates the API, settings and HTTP-endpoint reference from the code, includes the
changelog and traceability matrices from their source files, and verifies every example (DB-free
doctests in the docs build; server examples as tested `examples/*.py` files included into
pages). CI builds the docs on every pull request with warnings as errors; merges to `main`
publish `dev/`, release tags publish their `MAJOR.MINOR/` line and move `stable`. The README
shrinks to an overview and PyPI gains a Documentation link.

## Technical Context

**Language/Version**: Python ≥ 3.11 (docs built on 3.13 in CI; content covers 3.11–3.14)

**Primary Dependencies** (new `docs` dependency group only, see [research.md](research.md) R9):
sphinx, myst-parser, pydata-sphinx-theme, sphinx-design, sphinx-copybutton, sphinx-sitemap,
sphinx-notfound-page, sphinx-autobuild. Reused: playwright, axe-playwright-python (test group).

**Storage**: N/A for the site. Published HTML lives on the `gh-pages` branch (one folder per
version, see [contracts/publishing-layout.md](contracts/publishing-layout.md)).

**Testing**: `sphinx-build -W --keep-going -n` (html, doctest); `sphinx-build -b linkcheck`
(scheduled, non-blocking); pytest for the local extensions and publish script (unit, inside the
100% coverage gate); pytest `-m docs` suite with Playwright for axe and search checks on built
HTML; existing PostgreSQL-backed tests execute `examples/*.py`.

**Target Platform**: Static site on GitHub Pages; modern evergreen browsers, phone to desktop.

**Project Type**: Documentation for a Python library (plus small build tooling in `docs/_ext`
and `tools/`).

**Performance Goals**: Full docs build (html + doctest) ≤ 3 min in CI; merge-to-live ≤ 15 min
(SC-005).

**Constraints**: Docs build needs no database or network (except linkcheck); no third-party
tracking (FR-021); WCAG 2.1 AA (FR-018); docs dependencies never become runtime dependencies.

**Scale/Scope**: ~45 pages (6 sections, 16 guides), reference for 21 public subpackages,
~10 published versions over the project's life.

## Constitution Check

*GATE: evaluated before Phase 0 and re-checked after Phase 1 — PASS both times.*

| Principle | Assessment |
|---|---|
| I. Specification Conformance First | Supports it: conformance section publishes the supported specs, deviations and traceability matrices (FR-010); experimental features carry a uniform notice (FR-008), as Principle I requires for "API and docs". |
| II. Library, Not Application | No change to the library. Docs present Protocols as extension points and the default UI as overridable. No global state added. |
| III. Test-First, 100% coverage | Local Sphinx extensions (`docs/_ext`) and `tools/docs_publish.py` are typed Python with unit tests inside the coverage gate (coverage `source` extended to them). Examples remain covered by existing PostgreSQL tests. Docs/Playwright checks are an additional marker, not a coverage exemption. |
| IV. Strict Static Typing | `docs/_ext/*.py`, `docs/conf.py`, `tools/docs_publish.py` added to mypy/pyright strict scope. |
| V. Secure by Default | Static site, no analytics, no secrets in the build; publish job uses the scoped `GITHUB_TOKEN` with `contents: write` on `gh-pages` only. Docs must not show real secrets: examples use placeholders and `DevUserAuthenticator` warnings are reproduced. |
| VI. Modern, Readable, Documented | The build fails on missing public docstrings (`fracm_apicheck`), enforcing Principle VI mechanically. |
| VII. Stable Public API & SemVer | Reference documents exactly `__all__` names; per-minor-line versioned docs match SemVer; changelog page is the Keep-a-Changelog file itself. |
| Tech constraints: new deps need justification | Justified in research.md R9 (maintenance, license, purpose); all build-time only in the `docs` group. |
| Workflow gates | Adds a `docs` CI job to the mergeable-gate list (contributing page and constitution workflow section reference it). |

No violations → Complexity Tracking empty.

## Project Structure

### Documentation (this feature)

```text
specs/007-project-documentation/
├── plan.md              # This file
├── research.md          # Phase 0: tool and approach decisions
├── data-model.md        # Phase 1: versions, pages, manifests
├── quickstart.md        # Phase 1: validation guide
├── contracts/
│   ├── site-map.md            # required page tree and per-page contract
│   ├── page-conventions.md    # front matter, notices, examples, spec links
│   ├── publishing-layout.md   # gh-pages layout, versions.json schema, CI triggers
│   └── build-cli.md           # local/CI commands and their failure conditions
└── tasks.md             # Phase 2 (/speckit-tasks)
```

### Source Code (repository root)

```text
docs/
├── conf.py                      # Sphinx config (typed); version from fracm._version
├── Makefile                     # html, live, doctest, linkcheck
├── index.md                     # Home: lead, install, example, feature cards
├── _ext/
│   ├── fracm_apicheck.py        # __all__ coverage + empty-docstring + fragment checks
│   ├── fracm_settings.py        # `fracm-settings` directive (settings tables)
│   ├── fracm_endpoints.py       # `fracm-endpoints` directive (HTTP catalogue)
│   └── fracm_notices.py         # `experimental` / `spec` roles & directives
├── _static/                     # css (brand vars), logo, versions.json placeholder for local
├── _templates/                  # autosummary templates, 404 content
├── _search_queries.toml         # SC-006 queries → expected pages
├── getting-started/             # installation, concepts, quickstart
├── guides/                      # 16 task guides (contracts/site-map.md)
├── reference/                   # api/ (autosummary), protocols, settings, endpoints, errors, cli
├── conformance/                 # specs, experimental, deviations, traceability/, security
└── project/                     # changelog (include), contributing, migration, license, authors

examples/                        # existing + new guide examples with `# docs: start/end` markers
tools/docs_publish.py            # gh-pages folder update, versions.json, stable/ + root redirects
tests/
├── unit/docs/                   # tests for docs/_ext and tools/docs_publish.py (coverage gate)
├── docs/                        # -m docs: axe + search on built HTML, README checks
└── http/, e2e/                  # existing + new example tests (PostgreSQL)

.github/workflows/
├── ci.yml                       # + `docs` job: build -W -n, doctest, -m docs suite
└── docs.yml                     # publish on push to main / tags v*; weekly linkcheck

README.md                        # ≤150 lines, links to stable docs
pyproject.toml                   # `docs` dependency group; Documentation/Changelog URLs; mypy paths
```

**Structure Decision**: Single repository; documentation source in a top-level `docs/` tree next
to `src/`, build helpers in `docs/_ext` (Sphinx-specific) and `tools/` (CI publishing), matching
the existing `tools/` convention and the fhir.resources layout.

## Phase 0 / Phase 1 outputs

- [research.md](research.md): R1–R12 decisions (Sphinx + MyST + pydata theme; autosummary with
  `__all__`; local extensions; deploy-time versioning to `gh-pages`; example verification;
  link checks; a11y/search verification; metadata; local preview).
- [data-model.md](data-model.md): Documentation version, version manifest, page, guide,
  reference entry, conformance record, example region.
- [contracts/](contracts/): site map, page conventions, publishing layout, build CLI.
- [quickstart.md](quickstart.md): how to prove the feature works end to end.

## Risks

- **Importing `examples/smart_server.py` at build time** (R5) could start requiring a live
  database. Mitigation: unit test builds the endpoint catalogue with dummy env; failure is a
  build error, not silent.
- **pydata theme version-switcher JSON must be reachable at an absolute URL**: local builds use a
  bundled placeholder `versions.json`; CI sets `DOCS_VERSIONS_URL`.
- **First publish** needs GitHub Pages configured to serve `gh-pages` (one-time repo setting,
  documented in quickstart).

## Complexity Tracking

*No constitution violations.*
