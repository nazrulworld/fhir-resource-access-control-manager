---

description: "Task list for the fracm documentation site (feature 007)"
---

# Tasks: Project Documentation Site

**Input**: Design documents from `/specs/007-project-documentation/`

**Prerequisites**: plan.md, spec.md, research.md, data-model.md, contracts/, quickstart.md

**Tests**: Included. The constitution (Principle III) requires tests for all code; here that means
the local Sphinx extensions, the publish script, the example files and the reader checks (axe,
search, README).

**Organization**: Tasks are grouped by user story (US1–US6 from spec.md).

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependency on unfinished tasks).
- **[Story]**: US1–US6. Paths are relative to the repository root.

## Conventions for every task

- Pages are MyST Markdown and follow [contracts/page-conventions.md](contracts/page-conventions.md):
  front matter `html_meta.description` "≤ 160 chars", `fracm_status: experimental` where it applies,
  `{spec}`/`{rfc}` roles for spec links, no bare ```` ```python ```` fences.
- Guides use exactly the skeleton `Purpose`, `Prerequisites`, `Example`, `Configuration`,
  `Security considerations`, `Specification references` (optional `Troubleshooting`, `Next steps`).
- Examples: DB-free snippets are ```` ```{doctest} ````; anything needing PostgreSQL, keys or a
  running server goes in `examples/*.py` between `# docs: start <name>` / `# docs: end <name>`
  markers, is executed by a test, and is shown with `{literalinclude}`. Never copy example code
  into a page by hand.
- Content is rewritten from `README.md`, docstrings and `specs/00*/` — describe existing
  behaviour only; do not invent features. Mark App State and any other experimental feature with
  the `experimental` notice.
- Python under `docs/_ext/`, `docs/conf.py` and `tools/docs_publish.py` is fully typed (mypy
  `--strict`, pyright strict), ruff-clean, has Google-style docstrings, and has unit tests under
  `tests/unit/docs/` counted by the 100% coverage gate.
- After each phase, `make -C docs html doctest` must pass with zero warnings.

---

## Phase 1: Setup

**Purpose**: Dependencies, tool configuration and the empty Sphinx project.

- [X] T001 Create branch `007-project-documentation` from `main` and confirm `.specify/feature.json` points to `specs/007-project-documentation`
- [X] T002 Add a `docs` dependency group to `pyproject.toml` with `sphinx>=8`, `myst-parser`, `pydata-sphinx-theme`, `sphinx-design`, `sphinx-copybutton`, `sphinx-sitemap`, `sphinx-notfound-page`, `sphinx-autobuild` (recent versions, ≥ 2 weeks old); keep `[tool.uv] default-groups` unchanged; run `uv lock` to update `uv.lock`
- [X] T003 Update tool configuration in `pyproject.toml`: add `docs/conf.py` and `docs/_ext` to `[tool.mypy] files` and `[tool.pyright] include`; add marker `docs: checks on the built documentation (needs docs/_build/html and playwright chromium)` and extend `addopts` `-m` to `not benchmark and not a11y and not docs`; add `--cov=docs/_ext --cov=tools/docs_publish.py` and the matching `[tool.coverage.run] source` entries; add `--ignore=docs` so `--doctest-modules` does not import `docs/conf.py`
- [X] T004 [P] Add `docs/_build/` and `docs/reference/api/_autosummary/` to `.gitignore`
- [X] T005 [P] Create `docs/Makefile` with targets `html`, `doctest`, `linkcheck`, `live`, `clean` running `uv run --group docs python -m sphinx -W -n --keep-going -b <builder> docs docs/_build/<builder>` (and `sphinx-autobuild docs docs/_build/html` for `live`), exactly as in contracts/build-cli.md
- [X] T006 Create the directory skeleton `docs/{_ext,_static,_templates,getting-started,guides,reference,reference/api,conformance,conformance/traceability,project}/` and `tests/unit/docs/__init__.py`, `tests/docs/__init__.py`

---

## Phase 2: Foundational (blocks every story)

**Purpose**: A building, themed, checked site that every story adds pages to.

- [X] T007 Write `docs/conf.py` (typed): project metadata; `release` from `fracm._version.version`, `version` = `MAJOR.MINOR`; extensions `myst_parser`, `sphinx.ext.autodoc`, `sphinx.ext.autosummary`, `sphinx.ext.napoleon` (Google style only), `sphinx.ext.doctest`, `sphinx.ext.intersphinx` (python, pydantic, fastapi, sqlalchemy), `sphinx.ext.viewcode`, `sphinx_design`, `sphinx_copybutton`, `sphinx_sitemap`, `notfound.extension` and local `fracm_notices`, `fracm_apicheck`; `sys.path` insert for `docs/_ext`; `nitpicky = True`; MyST extensions `colon_fence`, `deflist`, `fieldlist`, `html_meta`/`html_admonition`, `heading_anchors = 3`; `copybutton_prompt_text = r">>> |\.\.\. |\$ "` with `copybutton_prompt_is_regexp = True` and `copybutton_only_copy_prompt_lines = False`; `html_baseurl` from `DOCS_BASE_URL`; no analytics options (FR-021)
- [X] T008 Configure `pydata-sphinx-theme` in `docs/conf.py`: `navbar_end` with `version-switcher`, `theme-switcher`, `navbar-icon-links` (GitHub, PyPI); `switcher = {"json_url": DOCS_VERSIONS_URL, "version_match": DOCS_VERSION_LABEL}` (defaults `_static/versions.json` and `dev`); `show_version_warning_banner = True`; `use_edit_page_button = True` with `html_context` github user `nazrulworld`, repo `fhir-resource-access-control-manager`, version `main`, doc_path `docs`; `navigation_with_keys = True`; `show_prev_next = True`; secondary sidebar `page-toc`, `edit-this-page`
- [X] T009 [P] Create `docs/_static/versions.json` (local placeholder with only `dev`) and `docs/_static/fracm.css` with brand CSS variables for light and dark (contrast ≥ 4.5:1 for text, ≥ 3:1 for UI), plus styling for `.fracm-experimental` notices and `.fragment` code blocks; register via `html_static_path`/`html_css_files`
- [X] T010 [P] Write failing tests `tests/unit/docs/test_notices.py` for `fracm_notices`: `{experimental}` directive renders an admonition with class `fracm-experimental` and the fixed text "This feature is experimental in SMART App Launch v2.2.0; its API may change in minor releases."; front matter `fracm_status: experimental` injects that notice under the H1; `{spec}`app-launch.html#x`` links to `https://hl7.org/fhir/smart-app-launch/STU2.2/app-launch.html#x`; `{rfc}`7636#section-4.2`` links to `https://www.rfc-editor.org/rfc/rfc7636#section-4.2`; invalid `fracm_status` values warn (use `sphinx.testing` fixtures with a tiny test project under `tests/unit/docs/roots/`)
- [X] T011 Implement `docs/_ext/fracm_notices.py` (directive `experimental`, roles `spec` and `rfc`, `source-read`/`doctree-read` hook for `fracm_status`) until T010 passes
- [X] T012 [P] Write failing tests `tests/unit/docs/test_apicheck_pages.py` for the page checks of `fracm_apicheck`: warn when a page lacks `html_meta.description` or it exceeds 160 characters; warn on a `literal_block` with language `python` that is not a doctest, a literalinclude, or a `code-block` with class `fragment` and a caption; warn when a page under `guides/` (except `index`) does not have the six required H2 sections in order; log `fragments: N` listing fragment locations
- [X] T013 Implement the page checks in `docs/_ext/fracm_apicheck.py` until T012 passes (API checks are added in US3)
- [X] T014 Create `docs/index.md` placeholder with a top-level `toctree` (hidden) for `getting-started/index`, `guides/index`, `reference/index`, `conformance/index`, `project/index`, and create each of those five `index.md` files with a title, description front matter and an empty `toctree`
- [X] T015 [P] Create `docs/_templates/404` content via `notfound_context` in `docs/conf.py` (title "Page not found", links to Home, Search and the version switcher) and `notfound_urls_prefix` derived from `DOCS_VERSION_LABEL` so assets resolve under `/<label>/`
- [X] T016 Add a `docs` job to `.github/workflows/ci.yml` (ubuntu, Python 3.13, `uv sync --locked --all-groups`) running `make -C docs html` and `make -C docs doctest`; upload `docs/_build/html` as an artifact
- [X] T017 Run `make -C docs html doctest`, `uv run mypy`, `uv run pyright`, `uv run ruff check .`, and `uv run pytest tests/unit/docs` and fix until all pass

**Checkpoint**: an empty but themed site builds with zero warnings in CI.

---

## Phase 3: User Story 1 - New integrator gets a working server from the docs alone (Priority: P1) 🎯 MVP

**Goal**: Home + Getting started lead a newcomer to a running server and a token (SC-001).

**Independent Test**: On a clean machine, follow only Home → Installation → Quickstart and get an
access token without reading the source or README.

- [X] T018 [P] [US1] Add `# docs: start <name>` / `# docs: end <name>` markers to `examples/minimal_server.py` (regions `settings`, `app`) and `examples/smart_server.py` (regions `users`, `server`, `guard`, `app-state`) without changing behaviour
- [X] T019 [P] [US1] Create `examples/quickstart_launch.py`: a script that, against a running `examples/smart_server.py`, registers a public client via `POST /admin/clients`, performs a standalone launch with PKCE S256 for demo user `alice` and patient `p1`, exchanges the code at `/token` and prints the token response; regions `register`, `authorize`, `token`
- [X] T020 [US1] Add test `tests/e2e/test_quickstart_example.py` (marker `postgres`) that starts `examples/smart_server.py` in-process (pattern of `tests/e2e/test_smart_example.py`) and runs `examples/quickstart_launch.py` against it through `httpx.AsyncClient`, asserting an access token, `token_type == "Bearer"`, `patient == "p1"` and `Cache-Control: no-store`
- [X] T021 [US1] Write `docs/index.md` (Home): lead sentence, badges (PyPI version, Python versions, Apache-2.0, CI), status admonition (pre-alpha; experimental marker for App State), `console` install block, ≤ 15-line `{doctest}` of `parse_scopes`/`check_access`/`negotiate` (from README "SMART scopes in 30 seconds"), "library, not a server" note, `sphinx-design` grid of cards linking every guide group (App State card shows the experimental notice), and links to Quickstart, Guides and Reference (US1-1)
- [X] T022 [P] [US1] Write `docs/getting-started/installation.md`: supported Python 3.11–3.14, `pip`/`uv` install, PostgreSQL requirement, `python -m fracm.db upgrade`, FHIR R4/R5 note, and next-step link to Concepts
- [X] T023 [P] [US1] Write `docs/getting-started/concepts.md`: SMART roles (authorization server, resource server, app, user), EHR vs standalone launch, backend services, scopes v1/v2 and granular scopes, tokens; a diagram (Mermaid via `sphinx-design`-free inline SVG or image in `docs/_static/`) of the launch flow; table mapping each public `fracm.*` subpackage to its role; next-step link to Quickstart
- [X] T024 [US1] Write `docs/getting-started/quickstart.md`: prerequisites (Docker, uv), `console` steps to start PostgreSQL and `examples/smart_server.py`, then `{literalinclude}` of the `register`, `authorize`, `token` regions of `examples/quickstart_launch.py` with explanation, expected output, and "what next" links to Guides (US1-2, US1-3)
- [X] T025 [US1] Fill `docs/getting-started/index.md` toctree (installation, concepts, quickstart) with a one-paragraph learning path; add `next`-style links at the end of every Getting started page

**Checkpoint**: MVP — Home and Getting started are complete and verified.

---

## Phase 4: User Story 2 - Integrator finds task-oriented guidance for each capability (Priority: P1)

**Goal**: The 16 guides of contracts/site-map.md, each following the guide skeleton (FR-007).

**Independent Test**: For each guide, reach it from Home in ≤ 3 clicks; the build's guide-skeleton
check passes; each guide has a verified example and ≥ 1 spec link.

- [X] T026 [US2] Fill `docs/guides/index.md`: grouped toctree (Scopes & discovery; Clients; Authorization server; Backend & token services; Resource server; Experimental; Operations) and a one-line summary per guide
- [X] T027 [P] [US2] Write `docs/guides/scopes.md` (parsing, v1/v2, granular `?param` scopes, `check_access`, `negotiate`) with `{doctest}` examples only; spec refs `scopes-and-launch-context.html`
- [X] T028 [P] [US2] Write `docs/guides/discovery.md` (`discovery_router`, absolute URLs, ETag/Cache-Control/CORS, capabilities, `associated_endpoints`) with a `{doctest}` of `build_smart_configuration`; spec ref `conformance.html`
- [X] T029 [P] [US2] Write `docs/guides/client-registry.md` (`ClientService`, admin API, `AdminPrincipal`, `If-Match`, Argon2id secrets shown once, `fracm_pre_authorized`, `fracm_app_state_trust`) using `{literalinclude}` of `examples/minimal_server.py` regions
- [X] T030 [P] [US2] Write `docs/guides/dynamic-registration.md` (RFC 7591/7592, initial access tokens default, open registration opt-in, software statements, self-update rules); `{rfc}` refs 7591, 7592
- [X] T031 [P] [US2] Write `docs/guides/authorization-server.md` (`smart_server`, standalone & EHR launch, `server.authz.launches.create`, `POST /launches`, PKCE S256 only, `aud`/`resource`, RFC 9207 `iss`, `prompt`/`max_age`/`login_hint`, hooks `UserAuthenticator`, `UserDirectory`, `ConsentPolicy`, `ScopePolicy`, `LaunchAuthorizer`, `DevUserAuthenticator` restrictions) with `{literalinclude}` of `examples/smart_server.py` regions `users` and `server`
- [X] T032 [P] [US2] Write `docs/guides/tokens.md` (RFC 9068 JWT access tokens + records, ID tokens and `fhirUser`, `offline_access`/`online_access`, rotation, family revocation, replayed codes, lifetimes from `TokenSettings`)
- [X] T033 [P] [US2] Write `docs/guides/client-authentication.md` (`none`, `client_secret_basic`, `client_secret_post`, `private_key_jwt` RS384/ES384, inline JWKS vs `jwks_uri`, `jti` replay, `jku` rules); `{rfc}` 7523
- [X] T034 [P] [US2] Create `examples/backend_services.py` (regions `register`, `assertion`, `token`): registers a backend client with a generated ES384 JWK and obtains a `system/` token via `private_key_jwt`; add test `tests/e2e/test_backend_services_example.py` (marker `postgres`) asserting `expires_in <= 300` and no refresh token
- [X] T035 [US2] Write `docs/guides/backend-services.md` using `examples/backend_services.py` regions; spec ref `backend-services.html`; RFC 8707 `resource` selection
- [X] T036 [P] [US2] Write `docs/guides/introspection-revocation.md` (resource-server registration and one-time credential, Bearer/Basic auth, per-base visibility, `{"active":false}`, credential rotation, client revocation, admin bulk revocation, mounting `introspection_router`/`revocation_router` individually); `{rfc}` 7662, 7009
- [X] T037 [P] [US2] Write `docs/guides/keys.md` (`DatabaseKeyProvider` RSA-3072, AES-256-GCM under master key, pre-published next key, rotation, startup refusal, `StaticKeyProvider`, `KeySettings`, `/jwks`)
- [X] T038 [P] [US2] Write `docs/guides/ui.md` (`UiSettings.theme` `--fracm-*` variables, `logo_url`, `product_name`, `extra_stylesheet`, `template_dirs` overrides, gettext locales and `tools/i18n.py`, `x_test` pseudo-locale, WCAG 2.1 AA, CSP, CSRF, no JavaScript)
- [X] T039 [P] [US2] Write `docs/guides/guard.md` (`GuardMiddleware`, `EnforcementCapabilities`, validation modes in-process/introspection/local JWT, 401/403/503 behaviour, patient context, shared types, granular narrowing, `access_context(scope).required` and `acknowledge`, integrator policies, `fracm.guard.testing.run_conformance`) with `{literalinclude}` of `examples/smart_server.py` region `guard` (US2-1)
- [X] T040 [P] [US2] Write `docs/guides/app-state.md` with front matter `fracm_status: experimental` (endpoint, three agreeing checks, trust defaults, limits, retention and `cleanup()`, custom `AppStateStore`, mounting under the FHIR base with `excluded_paths`, CORS) using `examples/smart_server.py` region `app-state`; spec ref `app-state.html` (US2-2)
- [X] T041 [P] [US2] Write `docs/guides/database.md` (`create_engine`, `session_provider`, `python -m fracm.db upgrade|check`, migrations shipped in the package, multi-instance safety via atomic conditional updates, testcontainers for tests)
- [X] T042 [P] [US2] Write `docs/guides/configuration.md`: how `AuthorizationServerSettings` composes `FhirEndpointSettings`, `RegistrationSettings`, `KeySettings`, `TokenSettings`, `UiSettings`, `AppStateSettings`; startup validation reports all problems at once; link to `reference/settings`
- [X] T043 [P] [US2] Write `docs/guides/deployment.md`: production checklist (TLS and issuer URLs, master key and secret storage, no `DevUserAuthenticator`, admin authorizer, workers and shared DB, key rotation lifespan, App State `cleanup()` schedule, CORS for browser apps, logging policy — no tokens/secrets in logs, reverse-proxy headers)
- [X] T044 [US2] Ensure every guide links each Protocol it mentions to its reference entry with `{py:class}` roles (US2-3); resolved by the `-n` build once US3 lands — until then add the roles and accept `nitpick_ignore` entries listed in `docs/conf.py`, which T053 removes

**Checkpoint**: all guides build, pass the skeleton check and have verified examples.

---

## Phase 5: User Story 3 - Developer looks up an exact API (Priority: P2)

**Goal**: Generated reference for every public `__all__` name, plus Protocol, settings, endpoint,
error and CLI catalogues.

**Independent Test**: 10 random `__all__` names each have an entry with signature, types and
docstring; build log shows `api coverage: N/N`.

- [X] T045 [P] [US3] Write failing tests `tests/unit/docs/test_apicheck_api.py`: given a fake package with `__all__ = ["a", "B"]` and a private `_c`, the check reports missing entries when a name in `__all__` was not documented, reports public names with empty docstrings as warnings, never lists `_c`, and logs `api coverage: 2/2 public names documented`
- [X] T046 [US3] Extend `docs/_ext/fracm_apicheck.py` with the API checks (iterate the 21 public `fracm.*` subpackages that define `__all__`, compare with objects registered in the Python domain after `env-check-consistency`, hook `autodoc-process-docstring` for empty docstrings) until T045 passes
- [X] T047 [US3] Configure autosummary in `docs/conf.py`: `autosummary_generate = True`, `autosummary_ignore_module_all = False`, `autodoc_typehints = "description"`, `autodoc_member_order = "bysource"`, `autodoc_default_options` (`members`, `show-inheritance`), and add templates `docs/_templates/autosummary/module.rst` and `class.rst` that list only `__all__` members
- [X] T048 [US3] Write `docs/reference/api/index.md` with an `{autosummary}` (`:recursive:`, `:toctree: _autosummary`) over every public subpackage: `fracm.admin`, `fracm.appstate`, `fracm.authz`, `fracm.clients`, `fracm.config`, `fracm.db`, `fracm.discovery`, `fracm.fhir`, `fracm.guard`, `fracm.guard.testing`, `fracm.introspection`, `fracm.jose`, `fracm.keys`, `fracm.registration`, `fracm.resource_servers`, `fracm.revocation`, `fracm.scopes`, `fracm.server`, `fracm.storage`, `fracm.token_endpoint`, `fracm.tokens`, `fracm.ui`, `fracm.web`; mark `fracm.appstate` experimental
- [X] T049 [P] [US3] Write failing tests `tests/unit/docs/test_settings_directive.py`: `fracm-settings` on a Pydantic model and on a frozen dataclass renders a table with columns Field, Type, Default, Description; nested settings objects render as linked sub-tables; `SecretStr` defaults render as `(secret)`; unknown import path is a build warning
- [X] T050 [US3] Implement `docs/_ext/fracm_settings.py` until T049 passes; register in `docs/conf.py`
- [X] T051 [P] [US3] Write failing tests `tests/unit/docs/test_endpoints_directive.py`: `fracm-endpoints` loads `examples/smart_server.py` with dummy env (`FRACM_DATABASE_URL=postgresql+asyncpg://u:p@localhost:1/x`, `FRACM_DEMO_ADMIN_TOKEN`, `FRACM_MASTER_KEY`, `FRACM_DEMO_USERS`) without opening a connection, and renders Method, Path, Purpose (first docstring line), Authentication; every router `smart_server` can mount appears; a route without a docstring is a warning
- [X] T052 [US3] Implement `docs/_ext/fracm_endpoints.py` until T051 passes; register in `docs/conf.py`
- [X] T053 [US3] Write `docs/reference/index.md`, `docs/reference/protocols.md` (every Protocol from `__all__` with purpose and link, grouped by subpackage), `docs/reference/settings.md` (`fracm-settings` for each settings object in `fracm.config`), `docs/reference/endpoints.md` (`fracm-endpoints`), `docs/reference/errors.md` (OAuth error codes, `PROBLEM_TYPE_PREFIX` problem types, guard 401/403/503, App State 403/412), `docs/reference/cli.md` (`python -m fracm.db` subcommands, `tools/i18n.py`); remove the temporary `nitpick_ignore` entries added in T044
- [X] T054 [US3] Fix any public docstring the new checks flag in `src/fracm/**` (docstring-only changes; no behaviour change) until `make -C docs html` passes

**Checkpoint**: reference complete; SC-002 verified by the build.

---

## Phase 6: User Story 4 - Security reviewer verifies conformance claims (Priority: P2)

**Goal**: Conformance & security section sourced from the traceability catalogues.

**Independent Test**: Answer "Is PKCE `plain` supported?" and "Which test covers SMART statement
X?" using only the conformance pages.

- [X] T055 [US4] Run `uv run python tools/traceability.py` and confirm `specs/00{1..6}-*/traceability.md` are current; add `docs/conformance/traceability/index.md` plus one page per feature that `{include}`s `../../../specs/<feature>/traceability.md` (relative-docs adjusted), so matrices are never copied (FR-010)
- [X] T056 [P] [US4] Write `docs/conformance/specifications.md`: SMART App Launch v2.2.0, RFC 6749, 6750, 7636, 7523, 7591, 7592, 7662, 7009, 9068, 8707, 9207, OpenID Connect Core 1.0 — each with version, what fracm implements, link to the guide
- [X] T057 [P] [US4] Write `docs/conformance/experimental.md`: App State and other IG-experimental items, stability promise (may change in minor releases), how they are marked
- [X] T058 [P] [US4] Write `docs/conformance/deviations.md`: collect each documented deviation/configurable SHOULD from `specs/00*/spec.md`, `plan.md` and `research.md` (section, fracm behaviour, rationale), including PKCE `plain` rejected and stricter readings chosen
- [X] T059 [P] [US4] Write `docs/conformance/security.md`: default lifetimes (codes ≤ 60 s, backend tokens ≤ 300 s, others ≤ 1 h, refresh rotation), hashing and constant-time comparison, key handling, `jti`/`jku` rules, logging policy, exact redirect matching, fail-closed guard, and vulnerability reporting (GitHub private advisories); add `SECURITY.md` at the repository root with the same reporting text and include it
- [X] T060 [US4] Fill `docs/conformance/index.md` toctree and summary

**Checkpoint**: conformance section complete.

---

## Phase 7: User Story 5 - Maintainer keeps the docs current with little effort (Priority: P2)

**Goal**: Automated publishing to GitHub Pages and checks that catch drift.

**Independent Test**: A PR with a broken link or failing doctest fails CI; a merge to `main`
updates `/dev/` within 15 minutes with no manual step.

- [X] T061 [P] [US5] Write failing tests `tests/unit/docs/test_docs_publish.py` for `tools/docs_publish.py` per contracts/publishing-layout.md: `--label` must be `dev` or match `^\d+\.\d+$` (exit 2 otherwise); target folder replaced atomically with `_build_info.json` `{"label","release","ref","sha"}`; an older `release` for an existing line exits 0 without changes; other version folders untouched; `versions.json` ordering "stable line first (name `X.Y (stable)`, `"preferred": true`), then `dev`, then lines descending"; exactly one `preferred` entry, none when only `dev` exists; `stable/` redirect pages per page of the newest line with `<link rel="canonical">`; root `index.html` redirects to `stable/` or `dev/`; `.nojekyll` and `robots.txt` (sitemap URL, `Disallow: /dev/`) written
- [X] T062 [US5] Implement `tools/docs_publish.py` (typed, stdlib only, `argparse`, `packaging`-free version comparison) until T061 passes
- [X] T063 [US5] Create `.github/workflows/docs.yml`: triggers `push` to `main`, `push` tags `v[0-9]+.[0-9]+.[0-9]+` (pre-release tags ignored), `schedule` weekly, `workflow_dispatch`; publish job (`permissions: contents: write`, `concurrency: docs-publish`, `cancel-in-progress: false`) builds with `DOCS_VERSION_LABEL` (`dev` or `MAJOR.MINOR` from the tag), `DOCS_VERSIONS_URL=<base>/versions.json`, `DOCS_BASE_URL=<base>/<label>/`, checks out `gh-pages` (creating an orphan branch if missing), runs `tools/docs_publish.py`, commits and pushes; linkcheck job runs `make -C docs linkcheck` with `continue-on-error: true` and uploads the report
- [X] T064 [US5] Extend the `docs` job in `.github/workflows/ci.yml`: build with `-W -n --keep-going`, run doctest, install Playwright Chromium and run `uv run pytest -m docs --no-cov`; make the job required in the contributing guide's gate list
- [X] T065 [P] [US5] Write `docs/project/contributing.md`: dev setup, all quality gates including the docs job, Spec Kit workflow, how to write a page (link to page conventions rewritten for contributors), how to add an example region, local preview with `make -C docs live`, and the one-time GitHub Pages setting (source `gh-pages`, `/`)
- [X] T066 [P] [US5] Write `docs/project/changelog.md` as `{include}` of `../../CHANGELOG.md` (FR-011), `docs/project/license.md` including `../../LICENSE` as literal text, `docs/project/authors.md`, `docs/project/migration.md` ("0.x is pre-alpha" and a section per minor line); fill `docs/project/index.md` toctree
- [X] T067 [US5] Update `.specify/memory/constitution.md` "Development Workflow & Quality Gates" to add the docs build (warnings as errors, doctest) to the mergeable gates, with a Sync Impact Report and PATCH bump to 1.0.1

**Checkpoint**: docs build on every PR and publish automatically.

---

## Phase 8: User Story 6 - Reader of an older release finds matching docs (Priority: P3)

**Goal**: Version switcher and outdated banner work across published versions.

**Independent Test**: With two published versions, the switcher moves to the same page (or the
version home) and the non-stable version shows a banner.

- [X] T068 [US6] Add test `tests/docs/test_versions.py` (marker `docs`): publish the built HTML twice with `tools/docs_publish.py` into a temp site as `dev` and `9.9` (the second build with `DOCS_VERSION_LABEL=9.9`), serve it with `http.server`, and with Playwright assert the switcher lists `9.9 (stable)` and `dev`, switching from `dev/guides/guard.html` lands on `9.9/guides/guard.html`, switching to a page missing in the target lands on the target root, and `dev` pages show the version warning banner while `9.9` does not
- [X] T069 [US6] Adjust `docs/conf.py`/`docs/_static/fracm.css` so the `dev` banner text reads "This is the development version (unreleased code)." and other non-stable versions say "You are reading an outdated version." with a link to stable, until T068 passes

**Checkpoint**: versioning verified end to end.

---

## Phase 9: Polish & Cross-Cutting

- [X] T070 [P] Create `docs/_search_queries.toml` with 20 queries and expected pages (at least: PKCE, introspection, revocation, App State, patient picker, key rotation, private_key_jwt, backend services, granular scopes, guard, consent, EHR launch, dynamic registration, migrations, CORS, refresh token, discovery, translations, conformance kit, settings)
- [X] T071 Add `tests/docs/test_search.py` (marker `docs`): serve `docs/_build/html`, for each query in `docs/_search_queries.toml` open `search.html?q=<text>` with Playwright and assert the expected page is among the first 10 results (SC-006); fail if an `expect` path does not exist
- [X] T072 [P] Add `tests/docs/test_a11y.py` (marker `docs`): reuse the axe helper from `tests/ui/test_a11y.py`, audit `index.html`, `guides/guard.html`, `reference/api/fracm.scopes.html` in light and dark schemes at 375 px and 1280 px widths, assert 0 WCAG 2.1 AA violations (SC-008) and no horizontal scroll at 375 px (FR-017)
- [X] T073 Rewrite `README.md` to ≤ 150 lines: description, status, install, the scopes example, one paragraph per capability with a link to its `stable` guide, development commands, license (FR-013); move nothing that is not already in the docs
- [X] T074 [P] Add `Documentation = "https://nazrulworld.github.io/fhir-resource-access-control-manager/stable/"`, `Changelog = ".../stable/project/changelog.html"` and `Source`/`Issues` GitHub URLs to `[project.urls]` in `pyproject.toml`
- [X] T075 Add `tests/docs/test_readme.py` (marker `docs`): `README.md` has ≤ 150 lines (SC-007); every README link under the docs base URL maps to an existing page in `docs/_build/html`; `uv build` metadata contains `Project-URL: Documentation` (FR-013)
- [X] T076 [P] Add per-page `html_meta.description` everywhere still missing, `robots.txt` via `html_extra_path`, and confirm `sitemap.xml` is produced with `html_baseurl` (FR-022)
- [X] T077 Add a CHANGELOG entry under `[Unreleased]` → `Added`: documentation site on GitHub Pages, `docs` dependency group, Documentation URL
- [X] T078 Run the full [quickstart.md](quickstart.md) validation (sections 1–7), including the six negative checks of section 2, and record results in `specs/007-project-documentation/quickstart.md` under a new "Results" heading
- [X] T079 Run all gates: `uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pyright && uv run pytest && uv run pytest -m docs --no-cov && make -C docs html doctest`; fix until green

---

## Dependencies & Execution Order

- **Setup (T001–T006)** → **Foundational (T007–T017)** → stories.
- **US1 (T018–T025)**: after Foundational. MVP.
- **US2 (T026–T044)**: after Foundational; T029/T031/T039/T040 use example regions from T018.
  Guide pages are independent of each other.
- **US3 (T045–T054)**: after Foundational; independent of US1/US2 except T053 removes the
  temporary `nitpick_ignore` entries from T044.
- **US4 (T055–T060)**: after Foundational; independent.
- **US5 (T061–T067)**: T061–T063 independent of content; T064 needs the `tests/docs/` suite
  (T071, T072, T075) to exist to be meaningful but can land first with an empty marker run.
- **US6 (T068–T069)**: after T062 (publish script) and T008 (switcher config).
- **Polish (T070–T079)**: after the stories whose pages they check; T073/T075 after US2–US4 so
  README links have targets.

## Parallel Opportunities

- Setup: T004, T005 together.
- Foundational: T009, T010, T012, T015 together; then T011 and T013.
- US1: T018, T019, T022, T023 together.
- US2: all guide pages T027–T043 marked [P] in parallel once T026 and T018 are done.
- US3: T045, T049, T051 (tests) together, then T046, T050, T052.
- US4: T056–T059 together.
- US5: T061, T065, T066 together.
- Across stories: US3, US4 and US5 can proceed in parallel with US2.

```text
# Example: US2 guides in parallel
T027 scopes.md | T028 discovery.md | T030 dynamic-registration.md | T033 client-authentication.md
T037 keys.md   | T038 ui.md        | T041 database.md             | T043 deployment.md
```

## Implementation Strategy

1. **MVP**: Setup + Foundational + US1 → a published-quality Home and Getting started; merge and
   (optionally) publish `dev/` manually with `tools/docs_publish.py` once US5's script exists.
2. **Content**: US2 guides, then US3 reference (both P1/P2 core value).
3. **Trust**: US4 conformance pages.
4. **Automation**: US5 publishing + CI checks (can be pulled earlier if `dev/` should go live
   with the MVP).
5. **Versions**: US6 once the first release tag after this feature is planned.
6. **Polish**: search/a11y/README/metadata, full quickstart validation.
