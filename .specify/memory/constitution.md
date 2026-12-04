<!--
Sync Impact Report (1.1.0, 2026-12-04, feature 007-project-documentation)
- Version change: 1.0.0 → 1.1.0 (MINOR: a mandatory quality gate is added)
- Modified sections: Development Workflow & Quality Gates (documentation build added to the
  mergeable gates); Principle VI (public docstrings are enforced by the documentation build)
- Templates: no changes required
- Deferred TODOs: none

Previous report:
- Version change: (template, unversioned) → 1.0.0
- Principles defined (initial ratification):
  I. Specification Conformance First
  II. Library, Not Application
  III. Test-First with Full Coverage (NON-NEGOTIABLE)
  IV. Strict Static Typing
  V. Secure by Default
  VI. Modern, Readable, Documented Python
  VII. Stable Public API & Semantic Versioning
- Added sections: Technology & Platform Constraints; Development Workflow & Quality Gates; Governance
- Removed sections: none
- Templates: plan/spec/tasks templates read the constitution at runtime; no edits required.
- Deferred TODOs: none
-->

# fhir-resource-access-control-manager (fracm) Constitution

## Core Principles

### I. Specification Conformance First

fracm is a Python implementation of HL7 SMART App Launch v2.2.0 and the specifications it
builds on: RFC 6749, RFC 6750, RFC 7636, RFC 7523, RFC 7591, RFC 7662, RFC 7009, RFC 9068,
RFC 8707 and OpenID Connect Core 1.0.

- Every SHALL/MUST (and SHALL NOT/MUST NOT) in these specifications that applies to a component
  fracm provides MUST be implemented. Each one MUST be traced to at least one automated test
  that cites the spec section in its docstring or test id.
- SHOULD-level requirements MUST be implemented by default. Where one is not implemented or is
  configurable, the deviation MUST be documented.
- Non-negotiable SMART rules, for example:
  - PKCE `S256` only; `plain` is rejected.
  - `aud` is mandatory on authorization requests.
  - `private_key_jwt` supports at least RS384 and ES384, with `jti` replay protection.
  - Token responses carry `Cache-Control: no-store`.
  - Discovery is served at `{fhir-base}/.well-known/smart-configuration` with absolute URLs.
- Experimental IG features (App State, `authorization_details`, `context-style`,
  `permission-online`, extended `launch/<type>`) MUST be clearly marked experimental in the API
  and docs.

Rationale: an authorization server is only useful if it interoperates. Ambiguity in the spec is
resolved in favour of the stricter, safer reading, and that choice is documented.

### II. Library, Not Application

fracm is a toolkit integrators use to build their own servers. It is not a turnkey service.

- Functionality is exposed through composable FastAPI `APIRouter`s, dependencies, and plain
  async Python APIs that work without HTTP.
- Deployment-specific behaviour MUST go through `typing.Protocol` extension points, for example
  `UserAuthenticator`, `ConsentProvider`, `PatientPicker`, `LaunchContextResolver`, storage
  repositories, and key/secret providers. Concrete defaults ship but MUST be replaceable.
- A default Jinja2 UI (login, consent, patient picker) ships for demos and MUST be overridable
  per template.
- Code is organised in cohesive subpackages with a single responsibility each, for example
  `fracm.scopes`, `fracm.jose`, `fracm.clients`, `fracm.server`, `fracm.guard`, `fracm.db`,
  `fracm.appstate`, `fracm.brands`. Pure domain logic such as scope parsing MUST NOT import
  FastAPI or SQLAlchemy.
- fracm MUST NOT own global state. Configuration is passed explicitly through a typed settings
  object.

Rationale: every EHR has a different identity, consent, and patient model. Hard-coding them
would make the library unusable.

### III. Test-First with Full Coverage (NON-NEGOTIABLE)

- Tests are written alongside or before the code they cover, using pytest with
  `pytest-asyncio`/`anyio`.
- CI MUST enforce 100% line and branch coverage on `src/fracm`. Exclusions need an inline
  `# pragma: no cover` with a justification comment.
- Unit tests cover pure logic. Integration tests run against real PostgreSQL through
  testcontainers. End-to-end tests drive the FastAPI app through `httpx.AsyncClient` across the
  full flows: EHR launch, standalone launch, backend services, refresh, introspection,
  revocation, dynamic registration, App State, and brands.
- Security-relevant validation (JWT assertions, PKCE, redirect URIs, scopes) MUST have negative
  tests for each rejection path.

### IV. Strict Static Typing

- All code, including tests, MUST be fully type-annotated and pass `mypy --strict` and pyright
  in strict mode, with no unjustified `type: ignore`.
- The package ships `py.typed`.
- Public data structures use Pydantic v2 models or frozen dataclasses. `Any` is not allowed on
  public signatures.

### V. Secure by Default

- All I/O is async: async SQLAlchemy with asyncpg, and `httpx.AsyncClient` for JWKS fetching.
- All JOSE operations use `joserfc`, which is backed by `cryptography`. Hand-rolled crypto is
  forbidden, as are `python-jose` and similar unmaintained libraries.
- Client secrets, authorization codes, refresh tokens, and similar values are stored only as
  hashes. Comparisons use constant-time functions.
- Lifetimes are short by default:
  - Authorization codes ≤ 60 s.
  - Backend-services access tokens ≤ 300 s.
  - Other access tokens ≤ 1 h.
  - Refresh tokens are rotated.
- `jti` replay is prevented. `jku` must match the registered JWKS URL. JWKS caching respects
  `Cache-Control`.
- Secrets, tokens, and assertions MUST NOT be logged. Error responses follow RFC 6749 §5.2
  without leaking internals.
- Redirect URIs match exactly. fracm MUST NOT act as an open redirector.

### VI. Modern, Readable, Documented Python

- The minimum Python version is 3.11. Code uses modern idioms such as `X | Y` unions,
  `match`, `StrEnum`, and `Self`. CI tests every supported CPython from 3.11 to the latest
  stable release.
- Ruff handles linting and formatting and MUST pass with zero warnings.
- Every public module, class, function, and Protocol has a docstring (Google style) explaining
  its purpose and, where relevant, the spec section it implements.
  The documentation build fails on a public name without one.
- Prefer small, explicit functions over clever abstractions. Do not add complexity without a
  documented need (YAGNI).

### VII. Stable Public API & Semantic Versioning

- Versions follow Semantic Versioning and are derived from git tags by `hatch-vcs`.
- The public API is whatever is exported from documented `__all__` lists. Anything under a
  `_private` module or name is internal.
- Breaking changes to the public API, the database schema (without an Alembic migration), or
  HTTP behaviour require a MAJOR bump once 1.0.0 is released.
- A `CHANGELOG.md` (Keep a Changelog format) is updated with every user-visible change.

## Technology & Platform Constraints

- **Runtime:** Python ≥ 3.11.
- **Web:** FastAPI on Starlette, with Pydantic v2.
- **Persistence:** PostgreSQL through async SQLAlchemy 2.x and asyncpg. Alembic migrations ship
  inside the package, and every schema change MUST come with a migration.
- **FHIR:** `fhir.resources`, with the FHIR version configurable. R4 uses the
  `fhir.resources.R4B` subpackage; R5 uses the default models. FHIR-version-specific code is
  isolated behind an adapter.
- **JOSE:** `joserfc` on `cryptography`.
- **Build & metadata:** `pyproject.toml` with hatchling and hatch-vcs. The distribution name is
  `fhir-resource-access-control-manager`, the import package is `fracm`, and the source lives
  under `src/fracm`.
- **License:** Apache-2.0.
- **CI/CD:** GitHub Actions running lint, type-check, the test matrix, and the coverage gate.
  Releases publish to PyPI through Trusted Publishing (OIDC). Long-lived API tokens are not
  allowed.
- New runtime dependencies require justification in the feature plan, covering maintenance
  status, license compatibility with Apache-2.0, and security record.

## Development Workflow & Quality Gates

- Features follow the Spec Kit flow: specify → clarify → plan → tasks → implement. Plans MUST
  include a Constitution Check.
- A change is mergeable only when all of the following pass: ruff, mypy --strict, pyright,
  pytest with the 100% coverage gate, an Alembic migration check (models and migrations in
  sync), and the documentation build (`make -C docs html doctest`, warnings as errors: every
  public name documented, every reference resolved, every example run).
- Each pull request states the spec sections it implements or touches.
- Security-sensitive changes (client authentication, token issuance, crypto, redirect handling)
  require explicit review against Principle V.

## Governance

This constitution supersedes other project conventions. Amendments are made with a pull request
that updates this file, includes a Sync Impact Report, and bumps the version:

- MAJOR when a principle is removed or redefined.
- MINOR when a principle or section is added or materially expanded.
- PATCH for clarifications.

Every plan and review MUST check compliance. Any deviation MUST be recorded in the plan's
Complexity Tracking table with a justification.

**Version**: 1.1.0 | **Ratified**: 2026-12-02 | **Last Amended**: 2026-12-04
