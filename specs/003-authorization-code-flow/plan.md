# Implementation Plan: Authorization Code Flow with PKCE, EHR & Standalone Launch, OIDC and Default UI

**Branch**: `003-authorization-code-flow` | **Date**: 2026-12-03 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/003-authorization-code-flow/spec.md`

## Summary

This feature delivers the user-facing half of the SMART authorization server:

- `/authorize` (GET and POST) with PKCE S256, `aud` checks, RFC 9207 `iss` on redirects, and the
  OIDC `prompt` / `max_age` / `nonce` parameters;
- EHR launch, through a launch registry that only binds a launch to an authenticated user, and
  standalone launch, through a patient picker and encounter resolver;
- `/token` with the `authorization_code` and `refresh_token` grants;
- client authentication by `none`, `client_secret_basic`, `client_secret_post` and
  `private_key_jwt` (with `jti` replay protection);
- RS256 JWT access tokens (RFC 9068) backed by revocable records;
- RS256 ID tokens with `fhirUser`, and a `/jwks` endpoint fed by a pluggable `KeyProvider`. The
  built-in provider generates RSA-3072 keys, stores them encrypted with AES-256-GCM, rotates them
  with pre-publishing and an overlap period, and fails closed;
- a production-grade default UI: Jinja2, Babel catalogues, CSS-variable theming, WCAG 2.1 AA, no
  JavaScript, CSRF protection and CSP.

All cross-request state is held in the shared database. Single-use operations use atomic
conditional updates, which makes the server multi-instance safe.

The technical approach is in [research.md](research.md) (R1–R13).

## Technical Context

| Field | Value |
|---|---|
| Language/Version | Python ≥ 3.11 (CI 3.11–3.14) |
| Primary Dependencies | Existing: FastAPI, Pydantic, SQLAlchemy/asyncpg, Alembic, joserfc, cryptography, httpx. **New runtime:** jinja2 ≥3.1.6, babel ≥2.19, python-multipart ≥0.0.34. **New test:** authlib (client-side interoperability), playwright with axe-playwright-python (a11y) |
| Storage | PostgreSQL. Migrations `0003` (`client.pre_authorized`) and `0004` (keys, sessions, transactions, launches, codes, access tokens, refresh families and tokens, assertion `jti`, consents) |
| Testing | pytest + anyio, the contract suite (memory and PostgreSQL), ASGI end-to-end browser-flow tests, Authlib interoperability, a two-instance test, Playwright + axe-core (`a11y` marker), a pseudo-locale test, a benchmark, conformance traceability |
| Target Platform | ASGI servers on Linux or macOS; multiple instances behind a load balancer |
| Project Type | Library: subpackages, mountable routers, Protocol hooks and default UI templates |
| Performance Goals | Token endpoint p95 < 100 ms at 100 concurrent exchanges (SC-005, excluding integrator hooks). A returning user with remembered consent completes in one redirect (SC-004) |
| Constraints | No secret or credential in logs, events or rows (digests only). No unencrypted private keys at rest. No JavaScript in the UI. Codes live ≤ 60 s. Fail closed on key problems |
| Scale/Scope | About 6 new subpackages and roughly 6–7k lines of source, about 25 templates and partials, 2 migrations |

There are no open NEEDS CLARIFICATION items. Clarify settled the remaining choice, the access
token algorithm, in research R3 (RS256).

## Constitution Check

*GATE: checked before Phase 0 and re-checked after Phase 1.*

| Principle | Gate | Pre | Post |
|---|---|---|---|
| I. Spec conformance | A new catalogue covers app-launch and scopes SHALLs (SMART-LAUNCH-\*), RFC 7636 MUSTs, the OIDC Core §3.1 checks fracm implements, RFC 9207, and RFC 7523 / asymmetric-auth assertion checks. FR-029 traceability is enforced in CI | ✅ | ✅ |
| II. Library, not application | `AuthorizationService`, `TokenService`, `KeyProvider` and `LaunchService` are framework-free and work on a `RequestContext` snapshot. Routers are thin. Authenticator, directory, consent, scope policy, launch authorizer, key provider and storage are all Protocols. The UI is overridable per template, per stylesheet and per locale | ✅ | ✅ |
| III. Test-first, 100% coverage | Negative tests for every authorize error, every `private_key_jwt` rejection, every replay; contract tests on both backends; the multi-instance test; the a11y and i18n audits | ✅ | ✅ |
| IV. Strict typing | mypy (with the pydantic plugin) and pyright strict. Hook Protocols are fully typed, and templates get typed context objects | ✅ | ✅ |
| V. Secure by default | PKCE S256 only. Exact redirect match and no open redirect. Single-use codes, launches and refresh tokens with replay revocation. `jti` replay table. Encrypted keys with fail-closed startup. Session cookies with `__Host-` prefix, HttpOnly and SameSite. CSRF, CSP and frame-ancestors `'none'`. The dev authenticator is opt-in and loopback-only | ✅ | ✅ |
| VI. Modern, documented Python | Google-style docstrings citing IG and RFC sections | ✅ | ✅ |
| VII. SemVer & public API | Contracts in `contracts/`. New settings sections are optional, so feature 002 configurations stay valid. Migrations are additive. CHANGELOG | ✅ | ✅ |
| Tech constraints | New dependencies: Jinja2 and Babel (BSD-3), python-multipart (Apache-2.0) at runtime; Authlib (BSD-3), Playwright (Apache-2.0) and axe-playwright-python (MPL-2.0, test-only, license to be confirmed in tasks) for tests. All are compatible | ✅ | ✅ |
| Workflow gates | ruff, mypy, pyright, pytest 100%, `alembic check`, traceability, plus new CI steps `a11y` (Chromium) and the pseudo-locale test | ✅ | ✅ |

No violations, so the Complexity Tracking table is empty.

## Project Structure

### Documentation (this feature)

```text
specs/003-authorization-code-flow/
├── plan.md  research.md  data-model.md  quickstart.md
├── contracts/{http-api.md, python-api.md}
├── checklists/requirements.md
└── tasks.md                      # /speckit-tasks
```

### Source Code

```text
src/fracm/
├── config/settings.py            # + TokenSettings, SessionSettings, KeySettings, UiSettings (optional sections)
├── discovery/document.py         # + authorize-post, authorization_response_iss_parameter_supported
├── context.py                    # LaunchContext, FhirContextItem (neutral; re-exported by fracm.authz)
├── i18n.py                       # N_() marker for translatable strings outside templates
├── storage/                      # NEW neutral layer: ports.py (UnitOfWork, SessionProvider, Clock, all repo
│                                 #   Protocols), records.py, memory.py. fracm.clients.ports/.memory re-export
├── clients/...                   # + pre_authorized field (model, validation, metadata admin-only)
├── keys/
│   ├── __init__.py  provider.py (KeyProvider, SigningKey, PublicJwk)  database.py (DatabaseKeyProvider)
│   ├── static.py (StaticKeyProvider)  crypto.py (AES-GCM wrap/unwrap, thumbprint)  router.py (/jwks)
├── tokens/
│   ├── __init__.py  model.py (IssuedTokens, RedeemedCode, records)  access.py (RFC 9068 minting)
│   ├── id_token.py  refresh.py (families, rotation, replay)  service.py (TokenService)
├── authz/
│   ├── __init__.py  request.py (parse/validate /authorize)  pkce.py  context.py (LaunchContext, FhirContextItem)
│   ├── hooks.py (Protocols + defaults, DevUserAuthenticator)  sessions.py  transactions.py
│   ├── launches.py (LaunchService)  consent.py (ConsentService, DefaultConsentPolicy)
│   ├── codes.py  events.py  service.py (AuthorizationService, AuthorizationStep)  errors.py
├── token_endpoint/
│   ├── __init__.py  client_auth.py (none/basic/post/private_key_jwt + jti)  grants.py  router.py
├── ui/
│   ├── __init__.py  environment.py (Jinja2 + i18n + ChoiceLoader)  locale.py  csrf.py  headers.py
│   ├── scope_text.py (describe_scopes)  router.py (authorize + login/patient/consent/logout)  launch_router.py
│   ├── templates/{base,login,patient,consent,error}.html + partials/
│   ├── static/fracm.css
│   └── locales/{en,x_test}/LC_MESSAGES/fracm.po  (compiled .mo at build)
├── server.py                     # smart_server_routers(...) convenience wiring
└── db/
    ├── tables.py                 # + new tables
    ├── repositories.py → repositories/ (split: clients.py, tokens.py, authz.py, keys.py)
    └── migrations/versions/{0003_client_pre_authorized.py, 0004_authorization.py}

hatch_build.py                    # build hook: compile .po → .mo
tools/i18n.py                     # regenerate / --check the en and x_test catalogues
examples/smart_server.py

tests/
├── unit/{keys,tokens,authz,token_endpoint,ui}/
├── contract/                     # + authz/token storage suites
├── e2e/                          # browser-flow driver, standalone, EHR, OIDC, refresh, multi-instance, Authlib
├── ui/                           # rendering, override, CSRF/headers, i18n pseudo-locale, a11y (marker)
├── security/                     # + key-at-rest, token leakage
├── conformance/app_launch.toml + test_app_launch_conformance.py
└── benchmarks/test_token_perf.py
```

**Structure decision**: one subpackage per responsibility, following the layering of features 001
and 002:
- `keys` and `tokens` are reusable by feature 004;
- `authz` holds the flow;
- `token_endpoint` holds client authentication and grants;
- `ui` is the only package that renders HTML.

`fracm.db.repositories` becomes a package because it would otherwise grow past 1,000 lines. Its
public names are re-exported unchanged, so the move is non-breaking.

## Phase Summary

- **Phase 0 (done)**: [research.md](research.md), decisions R1–R13.
- **Phase 1 (done)**: [data-model.md](data-model.md), [contracts/](contracts/),
  [quickstart.md](quickstart.md).
- **Phase 2 (next)**: `/speckit-tasks`. The expected order is:
  1. setup: dependencies, the build hook and the settings sections;
  2. foundational: keys, `RequestContext`, the `fracm.storage` ports (moved from `fracm.clients`)
     and migrations 0003/0004;
  3. US1: authorize, PKCE, codes, token exchange with public and symmetric clients, minimal pages;
  4. US2: launch registry and context;
  5. US3: OIDC ID tokens, `/jwks` and rotation;
  6. US4: full UI with i18n, theming, a11y and consent memory;
  7. US5: `private_key_jwt` and refresh tokens;
  8. polish: multi-instance, security, benchmark, example and docs.

## Complexity Tracking

No constitution violations, so there is nothing to justify.
