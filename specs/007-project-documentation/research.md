# Phase 0 Research: Project Documentation Site

All Technical Context unknowns are resolved below. Each entry: **Decision / Rationale /
Alternatives considered**.

## R1. Site generator

- **Decision**: Sphinx (≥ 8) with MyST-Parser, so pages are written in Markdown with full Sphinx
  directive and cross-reference support.
- **Rationale**:
  - Best-in-class API reference from type-annotated, Google-style docstrings (`autodoc` +
    `napoleon`), which the constitution mandates (Principle VI) and FR-009 depends on.
  - Built-in `doctest` builder for FR-012(a); `-W --keep-going` and `nitpicky` turn missing
    references and broken internal links into errors (FR-004).
  - Same family as the fhir.resources docs the user pointed to, so conventions carry over
    (sphinx-design cards, copy button, local `_ext` extensions).
  - MyST lets the site include `CHANGELOG.md` and `specs/*/traceability.md` directly (FR-010,
    FR-011) and lowers the barrier for contributors compared with reStructuredText.
- **Alternatives considered**:
  - *Material for MkDocs + mkdocstrings*: pleasant authoring, but the project is in maintenance
    mode (security/bug fixes only, ending 2026-11 to 2027-05 depending on the source) with work
    moved to Zensical. Starting a new site on it is a dead end.
  - *Zensical*: the successor, but still young and not compatible with the MkDocs plugin
    ecosystem (mkdocstrings, versioning) we would need. Revisit in a later release.
  - *Plain reStructuredText Sphinx (as in fhir.resources)*: works, but cannot include the
    Markdown changelog and traceability files natively and is harder for contributors.

## R2. Theme

- **Decision**: `pydata-sphinx-theme`.
- **Rationale**: Native JSON-driven version switcher that keeps the current page when switching
  and falls back to the version root when the page is missing (FR-020, edge case 1); built-in
  version-warning banner tied to the "preferred" version (FR-020); light/dark and responsive
  (FR-017); accessibility is an explicit project goal with axe tests upstream (FR-018);
  "edit this page" button, sidebar + on-page TOC, prev/next (FR-016); works with sphinx-design.
- **Alternatives considered**: *Furo* (used by fhir.resources): excellent reading experience but
  no version switcher or outdated banner, so both would be custom templates and JS to maintain.
  *Shibuya*, *Book theme*: smaller communities or no versioning story.

## R3. API reference generation (FR-009, SC-002)

- **Decision**: Built-in `sphinx.ext.autosummary` (recursive) + `sphinx.ext.autodoc` +
  `sphinx.ext.napoleon`, with `autosummary_ignore_module_all = False` so exactly the names in
  each public package's `__all__` are documented; `autodoc_typehints = "description"`. A small
  local extension `docs/_ext/fracm_apicheck.py` (a) fails the build when a public symbol has an
  empty docstring and (b) cross-checks that every `__all__` name of every public `fracm.*`
  package received a reference entry.
- **Rationale**: no new third-party dependency; dynamic import matches what users actually
  import; the `__all__` rule is the constitution's definition of public API (Principle VII).
- **Alternatives considered**: *sphinx-autoapi* (static analysis; maintained, but `__all__`
  handling and re-exports from private modules are its known weak spot); *sphinx-autodoc2*
  (good `__all__` support but release cadence unclear in 2026).

## R4. Settings catalogue (FR-006 §4, US3 scenario 3)

- **Decision**: Local extension `docs/_ext/fracm_settings.py` providing a `fracm-settings`
  directive that renders a table (field, type, default, description) from a Pydantic model's or
  frozen dataclass's fields, recursing into nested settings objects.
- **Rationale**: ~100 lines, typed, tested; avoids depending on `autodoc_pydantic`, whose release
  cadence trails Pydantic.
- **Alternatives considered**: `autodoc_pydantic` (extra dependency, lagging); hand-written tables
  (drift).

## R5. HTTP endpoint catalogue (FR-006 §4)

- **Decision**: Local extension `docs/_ext/fracm_endpoints.py` imports
  `examples/smart_server.py` with dummy environment values (no database connection is opened at
  import time), walks `app.routes` and renders method, path, summary (first docstring line) and
  authentication. A unit test asserts the extension sees every router `smart_server` can mount.
- **Rationale**: the example is the fully featured server already tested end to end, so the
  catalogue reflects real routes.
- **Alternatives considered**: FastAPI `app.openapi()` (most fracm endpoints are form/redirect
  OAuth endpoints and are partly excluded from the schema); hand-written table (drift).

## R6. Versioned publishing on GitHub Pages (FR-001, FR-003, FR-020, clarification Q1)

- **Decision**: Deploy-time versioning. Each CI run builds only its own ref and pushes the HTML
  into a folder of the `gh-pages` branch: `dev/` for `main`, `MAJOR.MINOR/` for a release tag
  (overwriting earlier patches of that line). A repository script `tools/docs_publish.py`
  regenerates `versions.json` (switcher manifest), `stable/` (redirect pages to the newest line)
  and the root `index.html` redirect from the folders present. GitHub Pages serves the
  `gh-pages` branch.
- **Rationale**: never rebuilds old releases (avoids the well-known failures of building
  historical refs with today's toolchain); one small, typed, tested script; no third-party
  versioning tool.
- **Alternatives considered**: *sphinx-multiversion* (and forks): builds all refs at build time,
  fragile with old refs, upstream unmaintained. *docs-versions-menu*: same deploy-time idea but
  brings its own menu that would clash with the theme switcher. *Read the Docs*: excluded, the
  user asked for GitHub Pages. *Pages artifact deployment (`actions/deploy-pages`)*: replaces the
  whole site each deploy, so it cannot keep other versions without re-downloading them.

## R7. Example verification (FR-012, FR-014, clarification Q2)

- **Decision**:
  - (a) DB-free snippets use MyST `{doctest}` blocks (or `>>>` blocks in `{eval-rst}`), run by
    `sphinx-build -b doctest` in the docs job.
  - (b) Server-level examples live in `examples/*.py` (new files per guide where needed) and are
    exercised by tests under `tests/http/` / `tests/e2e/` against PostgreSQL, as
    `minimal_server.py` and `smart_server.py` already are. Pages show them with
    `{literalinclude}` using `:start-after:` / `:end-before:` markers (`# docs: start <name>` /
    `# docs: end <name>`).
  - Illustrative fragments use a `{code-block}` with the class `fragment` and a caption stating
    why; the `fracm_apicheck` extension counts and lists them in the build log.
- **Rationale**: the docs build stays fast and database-free; examples are covered by the
  existing 100% coverage and PostgreSQL CI jobs.

## R8. Link checking (FR-004, edge case "external link unreachable")

- **Decision**: Internal links and cross-references: `nitpicky = True` + `-W` in every build
  (blocking). External links: `sphinx-build -b linkcheck` in a weekly scheduled job and on
  demand; failures open/annotate but never block merges.

## R9. Supporting extensions (new docs-only dependencies)

| Package | Purpose (FR) | Maintenance / license |
|---|---|---|
| `sphinx` | generator | PSF-backed, very active; BSD-2 |
| `myst-parser` | Markdown pages, includes (FR-010/011) | Executable Books, active; MIT |
| `pydata-sphinx-theme` | theme, switcher, banner (FR-016/017/018/020) | NumFOCUS projects, active; BSD-3 |
| `sphinx-design` | home cards, tabs | Executable Books, active; MIT |
| `sphinx-copybutton` | copy button excluding prompts (FR-019) | Executable Books, active; MIT |
| `sphinx-sitemap` | `sitemap.xml` (FR-022) | active; MIT |
| `sphinx-notfound-page` | 404 page with correct asset paths (FR-022) | Read the Docs, active; MIT |

All are build-time only, in a new `docs` dependency group; none become runtime dependencies of
the published package (constitution: Technology & Platform Constraints). Versions are pinned via
`uv.lock`. Per-page meta descriptions use MyST front matter (`html_meta`), so no OpenGraph
extension is needed. No analytics extension is enabled (FR-021).

## R10. Accessibility and search verification (FR-018, SC-006, SC-008)

- **Decision**: Reuse the project's existing Playwright + `axe-playwright-python` setup. A
  `tests/docs/` suite (marker `docs`, excluded from the default run and coverage) serves the
  built HTML with a local static server and (a) runs axe (WCAG 2.1 AA) on the home page, one
  guide and one reference page; (b) drives the search page for 20 queries listed in
  `docs/_search_queries.toml` and asserts the expected page appears in the first 10 results.
- **Rationale**: same tooling and CI pattern as the existing `a11y` job; no new dependencies.

## R11. Docs → package metadata (FR-013, clarification Q3)

- **Decision**: add `Documentation = "https://nazrulworld.github.io/fhir-resource-access-control-manager/stable/"`
  and `Changelog` to `[project.urls]`; rewrite `README.md` to ≤ 150 lines with links into the
  `stable` site. A docs test checks the README line count and that every README link to the site
  resolves to a built page.

## R12. Local preview (FR-005)

- **Decision**: `uv run --group docs sphinx-autobuild docs docs/_build/html` for live reload,
  plus a one-shot `uv run --group docs python -m sphinx -W --keep-going -b html docs
  docs/_build/html`. Both wrapped as `make -C docs live` / `make -C docs html` like
  fhir.resources. `sphinx-autobuild` is added to the `docs` group (active, MIT).
