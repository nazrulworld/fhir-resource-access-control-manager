# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project
adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.1.0] - 2026-12-09

### Fixed

- App State (**experimental**) review fixes:
  - `origin_of` keeps IPv6 brackets, so clients with IPv6 redirect URIs (for example
    `http://[::1]:8080/cb`) no longer crash App State requests and `cleanup()`.
  - The record cap counts every record the app's trust matches: the SQL pre-filter now ignores
    case and default ports, as `StateCodeTrust.matches` does.
  - The cap holds under concurrent creates: new `AppStateStore.create_within` counts and inserts
    atomically (a PostgreSQL advisory lock in `SqlAppStateStore`).
  - Global (subject-less) records are scoped to the FHIR base they were created through
    (`AppStateRecord.fhir_base`, migration `0007`); endpoints no longer share them.
  - When App State is mounted under the FHIR bases, `{base}/Basic` accepts only tokens issued
    for that base.
  - `SmartServer.guard()` excludes `Basic` on the endpoints where App State is mounted.
  - Extension values of every allowed type are checked against their FHIR JSON type.
- `GuardEndpoint.excludes` never excludes paths with `.`, `..`, empty or encoded-slash segments,
  so traversal under an excluded prefix is still guarded.
- An RFC 7592 self-update keeps the administrator-set `fracm_app_state_trust` and
  `fracm_pre_authorized` instead of resetting them.

### Changed

- `fracm.scopes.canonicalize` (and so `render_scopes` and token issuance) keeps an explicit
  `patient/` scope for a type outside the Patient compartment beside a `patient/` wildcard:
  `patient/*.rs patient/Medication.rs` is no longer reduced to `patient/*.rs`, so the
  resource-server guard can read the shared type. `keeps_shared_scope` exposes the rule.
- The README is now a short overview linking to the documentation.
- Every settings field and constant in the public API has a docstring; the documentation build
  fails on public names without one.

### Added

- Automated releases (feature 009): pushing a `vX.Y.Z` tag on `main` reruns every CI gate,
  builds once, publishes to TestPyPI and checks the install, then, after a maintainer's approval,
  publishes the same files to PyPI through Trusted Publishing (no stored tokens). See
  `docs/project/releasing.md`.
- Each GitHub release attaches `fracm-examples-X.Y.Z.zip`: the examples with a `pyproject.toml`
  pinned to that release and a `uv.lock`, verified on Python 3.11–3.14, plus the distributions
  and `SHA256SUMS`. CI checks the bundle against every build (`tools/examples_bundle.py`).

- User-access brands (SMART App Launch v2.2.0 brands.html, feature 008), in `fracm.brands`:
  - Brand Bundle publishing: each bundle is served publicly at `{brands.base_url}/{id}.json`
    as FHIR R4 JSON (User Access Brands Bundle, Brand and Endpoint profiles), with CORS, a weak
    `ETag` (`If-None-Match` gives 304), `Cache-Control`, gzip and HEAD. `brand_bundle_route`
    mounts a bundle at another address. Bundles are rendered once per change and never
    published while the data breaks a rule.
  - Validation of every brands.html rule and profile invariant (identifiers, hierarchy depth,
    portals and endpoints, categories, data-absent reasons, https URLs, discovery links), with
    rule codes and JSON pointers; `validate` and `render_bundle` also work without HTTP.
  - A replaceable `BrandStore` (`InMemoryBrandStore`, `fracm.db.SqlBrandStore`) and
    `BrandService`; `admin_router(..., brands=...)` adds `/brand-bundles` and `/brand-links`.
  - Discovery integration: `discovery_router(..., brands=...)` and
    `build_smart_configuration(..., brand_link=...)` derive `user_access_brand_bundle` and
    `user_access_brand_identifier` from the published bundle. Static fields keep working for
    bundles published elsewhere.
  - `BrandSettings` and `BrandSeed` (`AuthorizationServerSettings.brands`, disabled by
    default); the seed is loaded only into an empty store.
  - `smart_server(..., brand_store=..., brand_events=...)` and `SmartServer.brands` /
    `brand_publisher`; startup seeds and publishes, and the lifespan refreshes periodically.
  - Database migration `0008_user_access_brands`.
  - `fracm.web.http_cache` (`etag_matches`, `weak_etag`, `CORS_PUBLIC_HEADERS`), shared with
    discovery.
  - Guide `docs/guides/brands.md` and the example `examples/brands_server.py`.

- Documentation site on GitHub Pages: getting started, a guide per capability, a generated
  API, settings and HTTP endpoint reference, conformance and security pages with the
  traceability matrices, and the changelog. Each release line gets its own version
  (`/MAJOR.MINOR/`, with `/stable/` and `/dev/`), published by `.github/workflows/docs.yml`.
  Every Python example on it is executed in CI.
- `examples/quickstart_launch.py` and `examples/backend_services.py`, the runnable examples of
  the quickstart and the backend-services guide.
- Package metadata links to the documentation (`Documentation`, `Changelog`, `Source`,
  `Issues`), and `SECURITY.md` describes private vulnerability reporting.
- `fracm.appstate` (feature 006, **experimental**): SMART App State. `AppStateService` and
  `app_state_router` serve create, search, `If-Match` update and delete of `Basic` state records;
  trust from the client registry (`fracm_app_state_trust`, admin-only) with an origin default,
  plus `Basic` scopes; record cap, retention `cleanup()`, events. Stores: `InMemoryAppStateStore`,
  `fracm.db.SqlAppStateStore`, or any `AppStateStore`.
- `fracm.config.AppStateSettings`; discovery advertises `smart-app-state` and the App State
  `associated_endpoints` entry when enabled.
- `fracm.db`: migration `0006` (`fracm_app_state`, `fracm_app_state_orphan`,
  `fracm_client.app_state_trust`).
- `GuardEndpoint.excluded_paths`: paths under a guarded FHIR base passed through untouched.
- Guard token validators accept `audiences=` (one of several FHIR base URLs) besides `audience=`.

- `fracm.scopes`: SMART App Launch v2.2.0 scope handling.
  - `parse_scopes` / `parse_scope` cover:
    - v2 `cruds` scopes and v1 `.read` / `.write` / `.*` scopes;
    - granular `?param=value` scopes;
    - `launch`, `launch/<type>` and `launch/<type>?role=` scopes;
    - `openid`, `fhirUser` and `profile`;
    - `offline_access` and `online_access`;
    - extension scopes (`__name` or URI);
    - the SMART and OIDC URI forms.

    Every rejected token carries a stable `ReasonCode`.
  - `check_access` returns DENY, ALLOW, ALLOW_WITH_CONSTRAINTS (with alternative constraint
    sets) or NOT_DETERMINABLE for any FHIR interaction.
  - `negotiate` computes the granted scopes from the requested, client-allowed, server-supported
    and consented scopes. It supports lenient and strict policies, wildcard narrowing, launch,
    ID-token and refresh requirements, and v1 rendering for v1 requests.
  - `check_refresh_scope` enforces the subset rule at refresh time.
  - `canonicalize` / `render_scopes` produce deterministic, minimal output, optionally in URI form.
- `fracm.fhir`: `FhirVersion` (R4, R5) and a resource-type registry generated from
  `fhir.resources`. R4 accepts the R4B names plus the 4.0.1-only names.
- `fracm.config`: validated, frozen server settings. They support multiple FHIR base URLs sharing
  one authorization server, all 20 SMART capabilities, derived grant types and auth methods,
  and registration policy profiles. An inconsistent configuration raises one
  `ConfigurationError` that lists every problem.
- `fracm.discovery`: `build_smart_configuration` and `discovery_router`, which serves
  `{base}/.well-known/smart-configuration` with `ETag`/304, `Cache-Control` and CORS.
- `fracm.clients`: the client registry.
  - Strict validation with stable `ClientValidationCode`s.
  - Argon2id client secrets with rotation grace periods and rehash-on-verify.
  - Optimistic concurrency, lifecycle events, and an in-memory backend.
- `fracm.admin`: the administrative API (problem+json, `If-Match`, initial access tokens). It
  requires an authorizer.
- `fracm.registration`: RFC 7591 dynamic registration and RFC 7592 client configuration.
  - Access by initial access token (the default), opt-in open registration, or trusted
    software statements.
  - Policy profiles narrow scopes, grant types and audiences.
  - An optional `before_register` guard, for example for rate limiting.
- `fracm.jose`:
  - public JWK Set validation;
  - an SSRF-safe JWKS fetcher (connects only to the validated IP, no redirects, size and
    time limits, `Cache-Control`-aware, single-flight, throttled refetch);
  - software statement verification;
  - `fracm.jose.resolver.ClientKeyResolver`, which implements the IG `jku` algorithm.
- `fracm.db`: PostgreSQL repositories (SQLAlchemy Core and asyncpg), and Alembic migrations
  `0001` and `0002` with a dedicated `fracm_alembic_version` table. Run them with
  `python -m fracm.db upgrade|downgrade|check`.
- `fracm.web` (shared problem+json and OAuth error responses), `fracm.oauth` (shared OAuth
  enums) and `fracm.errors.FracmError`.
- `fracm.server.smart_server`: one-call wiring of discovery, `/jwks`, `/authorize` with the
  default UI, `/token` and optionally `POST /launches`, with a lifespan that loads the UI and
  checks signing keys periodically.
- `fracm.authz`: the authorization code flow.
  - `AuthorizationService`: request validation (research R10), sessions, browser-bound
    transactions, EHR launch consumption, scope negotiation, patient and encounter selection,
    consent with memory, single-use 60-second codes and replay revocation.
  - Hooks: `UserAuthenticator`, `UserDirectory`, `ConsentPolicy`, `ScopePolicy`,
    `LaunchAuthorizer`, plus `DevUserAuthenticator` for development.
  - `LaunchService` and `IssuedLaunch` for EHR launches; `ConsentService` and
    `DefaultConsentPolicy`; audit `AuthorizationEvent`s that never carry secrets.
- `fracm.context`: `LaunchContext` and `FhirContextItem` (re-exported from `fracm.authz`).
- `fracm.tokens`: RS256 JWT access tokens (RFC 9068), ID tokens with `at_hash` and `fhirUser`,
  refresh-token families with rotation, reuse detection, offline/online lifetimes, and
  `TokenService`.
- `fracm.token_endpoint`: `ClientAuthenticator` (`none`, `client_secret_basic`,
  `client_secret_post`, `private_key_jwt`), `PrivateKeyJwtVerifier` with `jti` replay
  protection, `GrantHandler` (`authorization_code`, `refresh_token`) and `token_router`.
- `fracm.keys`: `KeyProvider`, `DatabaseKeyProvider` (RSA-3072, AES-256-GCM at rest, rotation
  with pre-publishing, fail-closed startup, `rewrap`), `StaticKeyProvider` and `jwks_router`.
- `fracm.ui`: the default UI (sign-in, patient picker, consent, errors) with Jinja2 templates
  loaded at startup, gettext catalogues (`en` and the `x_test` pseudo-locale), theming, template
  overrides, CSRF protection, strict security headers, `describe_scopes` and `ui_router`.
- `fracm.storage`: the storage Protocols, records and in-memory backend, shared by every
  package (`fracm.clients.ports` and `fracm.clients.memory` re-export the previous names).
- `fracm.db`: migrations `0003` (`fracm_client.pre_authorized`) and `0004` (signing keys,
  sessions, transactions, launches, codes, access tokens, refresh families and tokens,
  assertion `jti`s, consents); `fracm.db.repositories` is now a package.
- Clients: the administrator-only `fracm_pre_authorized` field, which skips consent. Dynamic
  registration rejects it.
- Discovery: `authorize-post` and `authorization_response_iss_parameter_supported` when the
  authorization endpoint is served.
- Build: a hatch build hook compiles the translation catalogues into the wheel.
- Backend services (`backend-services.html`): the `client_credentials` grant at `/token`
  (`fracm.token_endpoint.ClientCredentialsGrant`), `private_key_jwt` only, RFC 8707
  `resource`/`aud` selection with `invalid_target`, `system/`-only scopes, and
  `TokenSettings.backend_access_token_lifetime` (default and maximum 300 s). Wired by
  `smart_server` when `backend_services_enabled` is set.
- `fracm.tokens.TokenInspector`: recognises this server's access and refresh tokens and decides
  whether they are active (signature with a published key, issuer, expiry, revocation, client
  status). `TokenService` gains `issue_for_client`, `revoke_access_token` and `revoke_grant`.
- `fracm.introspection`: RFC 7662 introspection (`IntrospectionService`,
  `introspection_router`) with SMART launch context, `fhirUser`, audience binding, and one
  byte-identical `{"active":false}` for every inactive token.
- `fracm.resource_servers`: the registry of resource servers allowed to introspect, bound to
  their FHIR base URLs, with opaque `frs_` credentials stored as SHA-256 digests and rotation
  with a grace period.
- `fracm.revocation`: RFC 7009 revocation (`RevocationService`, `revocation_router`); revoking a
  refresh token ends its whole grant. `GrantAdministration` lists a user's grants and revokes
  one grant, a user's grants or a client's grants, removing remembered consent.
- `fracm.admin.admin_router`: optional `resource_servers=` (`/resource-servers` routes) and
  `grants=` (`GET /grants`, `POST /grants/revoke`).
- `smart_server`: mounts the introspection and revocation endpoints when their URLs are
  configured; new `resource_servers` and `negotiation_policy` arguments; `SmartServer` gains
  `inspector`, `resource_servers`, `revocation` and `grants`.
- `fracm.authz.AuthorizationEventType`: `TOKEN_INTROSPECTED`, `TOKEN_REVOKED`,
  `GRANTS_REVOKED`.
- `fracm.web.forms`: the shared form parsing and error responses of the back-channel endpoints.
- `fracm.db`: migration `0005` (`fracm_resource_server` and bulk-revocation indexes).
- `fracm.guard` (feature 005): the resource-server guard. `GuardMiddleware` (raw ASGI) and
  `Guard` validate bearer tokens (`InProcessValidator`, `IntrospectionValidator`,
  `LocalJwtValidator`), decide FHIR interactions from scopes, narrow `patient/` and granular
  searches, check write bodies, and hand required constraints (`PatientMembership`,
  `SearchConstraint`) to the FHIR server, which must acknowledge them. Policies for operations,
  batches, `user/` access and shared types fail closed. `GuardEvent`s for every decision.
- `fracm.guard.testing`: the conformance kit (`ReferenceFhirServer`, `run_conformance`).
- `fracm.config`: `GuardSettings`, `GuardEndpoint`.
- `fracm.fhir.patient_compartment`: the FHIR Patient compartment (4.0.1, 5.0.0), generated by
  `tools/gen_compartments.py`.
- `SmartServer.guard()`: a guard validating against the server's own token records.

### Changed

- `fracm.scopes.ScopeError` now also derives from `fracm.errors.FracmError`. It is still a
  `ValueError`.
