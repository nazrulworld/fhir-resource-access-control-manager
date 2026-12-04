# Contract: Site Map

The published site MUST contain at least these pages (paths relative to a version root, without
`.html`). Each section has an `index` page linking its children. Click depth from Home is noted
for SC-003 (Home → section index → page = 2 clicks).

## Home

| Path | Content |
|---|---|
| `index` | Lead sentence, status badges (PyPI, Python versions, license, CI), install command, a ≤ 15-line scope doctest, "library, not a server" note, feature cards (grid) linking to every guide group, experimental notice for App State card. |

## Getting started (`getting-started/`)

| Path | Content |
|---|---|
| `installation` | Python versions, `pip`/`uv` install, PostgreSQL requirement and migrations command, optional FHIR R4/R5 note. |
| `concepts` | SMART roles (authorization server, resource server, app, user), launch types, scopes v1/v2, tokens; diagram; how fracm maps to them (subpackage table). |
| `quickstart` | Run `examples/minimal_server.py` then `examples/smart_server.py`; register a client; complete a standalone launch and get a token (SC-001). All code included from tested examples. |

## Guides (`guides/`)

| Path | Topic | Experimental |
|---|---|---|
| `scopes` | Parsing, access decisions, negotiation | |
| `discovery` | `.well-known/smart-configuration` | |
| `client-registry` | Clients, admin API, secrets, `If-Match` | |
| `dynamic-registration` | RFC 7591/7592, initial access tokens, software statements | |
| `authorization-server` | `smart_server`, standalone & EHR launch, PKCE, `prompt`, hooks | |
| `tokens` | Access/ID/refresh tokens, rotation, OIDC | |
| `client-authentication` | none, secret basic/post, `private_key_jwt` | |
| `backend-services` | `client_credentials`, `system/` scopes | |
| `introspection-revocation` | Resource-server credentials, RFC 7662/7009, bulk revoke | |
| `keys` | `DatabaseKeyProvider`, rotation, master key, `StaticKeyProvider` | |
| `ui` | Theming, templates, translations, accessibility, CSRF/CSP | |
| `guard` | Resource-server guard, validation modes, constraints, conformance kit | |
| `app-state` | App State endpoint, trust, limits, retention, custom store | yes |
| `database` | Engine, sessions, migrations, multi-instance safety | |
| `configuration` | Overview of settings objects and how they compose (links to reference) | |
| `deployment` | Production checklist: TLS, secrets, CORS, workers, cleanup jobs, logging | |

## Reference (`reference/`)

| Path | Content |
|---|---|
| `api/index` + `api/fracm.<pkg>` | One page per public subpackage (all with `__all__`), autosummary-generated. |
| `protocols` | Catalogue of every extension-point Protocol with one-line purpose and link. |
| `settings` | `fracm-settings` tables for every settings object in `fracm.config`. |
| `endpoints` | `fracm-endpoints` HTTP catalogue. |
| `errors` | OAuth error codes, problem types (`PROBLEM_TYPE_PREFIX`), guard/App State status codes. |
| `cli` | `python -m fracm.db` commands; `tools/*` scripts used by integrators (`i18n.py`). |

## Conformance & security (`conformance/`)

| Path | Content |
|---|---|
| `specifications` | Supported specs with versions (SMART v2.2.0, RFCs, OIDC Core). |
| `experimental` | Experimental features and their stability promise. |
| `deviations` | Each SHOULD not implemented/configurable: section, behaviour, rationale. |
| `traceability/index` + one page per feature | Included `specs/<feature>/traceability.md`. |
| `security` | Defaults (lifetimes, hashing, keys, logging), threat notes, vulnerability reporting. |

## Project (`project/`)

| Path | Content |
|---|---|
| `changelog` | `{include}` of `CHANGELOG.md`. |
| `contributing` | Dev setup, quality gates (incl. docs job), Spec Kit workflow, writing docs. |
| `migration` | Upgrade notes per minor line (starts with "0.x is pre-alpha"). |
| `license` | Apache-2.0 text include. |
| `authors` | Contributors. |

## Global

`404` (custom not-found page), `search`, `genindex`, `sitemap.xml`; `dev` pages are marked
`noindex`.
