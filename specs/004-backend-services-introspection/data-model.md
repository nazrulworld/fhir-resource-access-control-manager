# Data Model: Backend Services, Token Introspection and Revocation

**Feature**: 004-backend-services-introspection | **Date**: 2026-12-03

This feature adds one table (resource servers), a few indexes, and no new token tables:
backend-service tokens, revocations and grants all live in the feature 003 records
(`fracm_access_token`, `fracm_refresh_family`, `fracm_refresh_token`, `fracm_consent`).

## 1. Settings (additions)

| Setting | Type | Default | Rule |
|---|---|---|---|
| `TokenSettings.backend_access_token_lifetime` | int (s) | 300 | `60 ≤ x ≤ 300` (FR-005, Constitution V) |
| `TokenInspector` construction | — | — | requires `issuer` (`ConfigurationError` otherwise); not a settings rule, so discovery-only configurations stay valid |

Existing settings used as switches: `backend_services_enabled`, `introspection_endpoint`,
`revocation_endpoint`, `allow_non_system_scopes_for_backend`.

## 2. Resource server (new) — `fracm.resource_servers.model`

`ResourceServer` (frozen dataclass, public):

| Field | Type | Rules |
|---|---|---|
| `id` | str | `rs_` + 22 url-safe chars, generated, immutable |
| `name` | str | 1–200 chars |
| `fhir_base_urls` | frozenset[str] | non-empty; each normalised and equal to a configured endpoint `base_url` (FR-008a) |
| `status` | `ResourceServerStatus` | `active` \| `disabled` |
| `created_at`, `updated_at` | datetime (UTC) | |
| `version` | int | optimistic concurrency, +1 on every change |
| `previous_valid_until` | datetime \| None | end of the rotation grace of the previous credential |

`ResourceServerDraft` (input): `name`, `fhir_base_urls`.

`IssuedCredential` (returned once): `resource_server: ResourceServer`, `credential: str`
(`repr=False`).

Credential storage (`fracm.storage.records.ResourceServerRecord`, never public):

| Field | Type | Notes |
|---|---|---|
| `credential_digest` | bytes (32) | SHA-256 of the current credential, unique |
| `previous_digest` | bytes \| None | SHA-256 of the previous credential, unique when set |
| `previous_valid_until` | datetime \| None | previous credential accepted while `now < previous_valid_until` |

**State transitions**

```text
          register ──► active ──disable──► disabled ──enable──► active
                         │  ▲                 │
          rotate(grace) ─┘  └─────────────────┘ (rotation allowed in both states)
                         │
                       delete ──► (gone; credentials stop working at once)
```

- `rotate(grace)`: new credential becomes current; old current becomes previous with
  `previous_valid_until = now + grace` (grace 0…30 days, default 24 h). A second rotation drops
  the older previous credential immediately.
- Disabling rejects both credentials; enabling restores them (rotation grace is not extended).

### Table `fracm_resource_server` (migration 0005)

| Column | Type | Constraints |
|---|---|---|
| `id` | text | PK |
| `name` | text | not null |
| `fhir_base_urls` | text[] | not null, `cardinality > 0` |
| `status` | text | not null, check in (`active`, `disabled`) |
| `credential_digest` | bytea | not null, unique |
| `previous_digest` | bytea | unique (nullable) |
| `previous_valid_until` | timestamptz | |
| `created_at`, `updated_at` | timestamptz | not null |
| `version` | integer | not null |

## 3. Backend-service grant (no new storage)

A client-credentials issuance is an `AccessTokenRecord` with:

| Field | Value |
|---|---|
| `client_id` | the backend service |
| `user_id` | `None` |
| `aud` | the chosen FHIR base URL (R4) |
| `scopes` | granted `system/` scopes (canonical) |
| `context` | `{}` |
| `code_id`, `refresh_family_id` | `None` |
| `expires_at` | `issued_at + backend_access_token_lifetime` |

JWT claims: `iss`, `sub` (= `client_id`), `aud`, `client_id`, `scope`, `iat`, `exp`, `jti`;
header `typ: at+jwt`, RS256.

## 4. Token inspection results — `fracm.tokens.inspection`

```python
@dataclass(frozen=True, slots=True)
class InspectedAccessToken:
    record: AccessTokenRecord
    claims: Mapping[str, JsonValue]   # verified JWT claims
    client_active: bool
    def is_active(self, now: datetime) -> bool: ...

@dataclass(frozen=True, slots=True)
class InspectedRefreshToken:
    token: RefreshTokenRecord
    family: RefreshFamily
    client_active: bool
    def is_active(self, now: datetime) -> bool: ...
    def expires_at(self) -> datetime: ...   # min(idle, absolute)

InspectedToken = InspectedAccessToken | InspectedRefreshToken
TokenTypeHint = Literal["access_token", "refresh_token"]
```

**Activity rules** (FR-010, FR-011):

| Kind | Active when all hold |
|---|---|
| Access | signature verifies with a published key; `typ` is `at+jwt`; `iss` = issuer; `exp > now`; `record.revoked_at is None`; client active |
| Refresh | `rotated_at is None`; `idle_expires_at > now`; `family.revoked_at is None`; `family.absolute_expires_at > now`; client active |

"Client active" is `client.status == 'active'` from the same query; a deleted client counts as
inactive.

## 5. Introspection result — `fracm.introspection`

`IntrospectionResult` (frozen): `active: bool`, `claims: Mapping[str, JsonValue]` (empty when
inactive). `to_body() -> bytes`: when inactive, always the constant `b'{"active":false}'`.

Active field mapping:

| Response field | Access token source | Refresh token source |
|---|---|---|
| `active` | `true` | `true` |
| `scope` | `record.scopes` | `family.scopes` |
| `client_id` | `record.client_id` | `family.client_id` |
| `exp` | `record.expires_at` | `min(token.idle_expires_at, family.absolute_expires_at)` |
| `iat` | `record.issued_at` | `token.issued_at` |
| `iss` | `settings.issuer` | `settings.issuer` |
| `aud` | `record.aud` | `family.aud` |
| `sub` | `user_id`, or `client_id` for backend tokens | `family.user_id` |
| `token_type` | `"Bearer"` | — |
| launch context (`patient`, `encounter`, `fhirContext`, `need_patient_banner`, `smart_style_url`, `intent`, `tenant`, …) | `GrantContext.from_json(record.context).launch.to_token_response()` | — |
| `fhirUser` | when the scope contains `fhirUser` and the context has one | — |

An active token whose `aud` is not in the caller's `fhir_base_urls` is reported inactive
(FR-008a).

## 6. Grant (administrative view) — `fracm.revocation`

`GrantView` (frozen, public; never holds token values or digests):

| Field | Type | Source |
|---|---|---|
| `id` | str | `f.<family uuid>` or `t.<jti>` |
| `kind` | `Literal["offline", "online", "access", "backend"]` | family kind; standalone access token with/without `user_id` |
| `client_id` | str | |
| `user_id` | str \| None | `None` for `backend` |
| `aud` | str | |
| `scopes` | str | |
| `created_at` | datetime | family `created_at` / token `issued_at` |
| `expires_at` | datetime | family `absolute_expires_at` / token `expires_at` |

Listed grants are active ones only (not revoked, not expired). Families are not filtered by
client status, so an administrator still sees grants of a disabled client and can revoke them.

`GrantFilter` (validated input): exactly one of

- `grant_id`;
- `user_id` (optionally with `client_id`);
- `client_id` alone.

`RevocationOutcome`: `revoked: int` — families + standalone access tokens revoked.

**Bulk revocation steps** (one unit of work):

1. Families matching the filter and not yet revoked → `revoked_at = now`; collect ids.
2. Access tokens of those families → `revoked_at = now`.
3. Standalone access tokens matching the filter (`refresh_family_id is null`, not revoked,
   not expired) → `revoked_at = now`.
4. Consent: `(user_id, client_id)` → `consents.delete(user_id, client_id)`; `user_id` only →
   `consents.delete(user_id, None)`; `client_id` only → `consents.delete_for_client(client_id)`;
   single family grant → delete the consent of that family's user and client.

## 7. Storage port additions — `fracm.storage.ports`

| Repository | New method | Purpose |
|---|---|---|
| `AccessTokenRepository` | `inspect(jti) -> tuple[AccessTokenRecord, bool] \| None` | record + client active, one query |
| | `revoke(jti, now) -> bool` | revoke one token (FR-015) |
| | `revoke_standalone(*, user_id, client_id, now) -> int` | bulk; at least one filter |
| | `list_standalone_active(*, user_id, client_id, now) -> list[AccessTokenRecord]` | grant listing |
| `RefreshTokenRepository` | `inspect(digest) -> tuple[RefreshTokenRecord, RefreshFamily, bool] \| None` | token + family + client active |
| | `revoke_families(*, user_id, client_id, now) -> list[UUID]` | bulk |
| | `list_active_families(*, user_id, client_id, now) -> list[RefreshFamily]` | grant listing |
| `ConsentRepository` | `delete_for_client(client_id) -> int` | client-wide consent removal |
| `ResourceServerRepository` (new) | `add`, `get`, `list`, `update(expected_version)`, `delete`, `find_by_digest(digest) -> ResourceServerRecord \| None` | registry |
| `UnitOfWork` | `resource_servers` property | |

Both the in-memory backend and the SQLAlchemy backend implement them; the contract suite runs
against both.

## 8. Migration `0005_token_lifecycle`

- Create `fracm_resource_server` (§2).
- Indexes: `ix_fracm_access_token_user_id`, `ix_fracm_access_token_client_id`,
  `ix_fracm_refresh_family_user_id`, `ix_fracm_refresh_family_client_id`,
  `ix_fracm_consent_client_id`.
- Additive only; downgrade drops them. `alembic check` stays clean.

## 9. Events (additions to `AuthorizationEventType`)

| Type | `client_id` | `details` |
|---|---|---|
| `TOKEN_ISSUED` (reused) | backend service | `grant_type: "client_credentials"`, `aud` |
| `TOKEN_INTROSPECTED` | token's client if active, else `""` | `resource_server_id`, `active` |
| `TOKEN_REVOKED` | revoking client | `kind: "access" \| "refresh"`, `by: "client"` |
| `GRANTS_REVOKED` | filter's `client_id` or `""` | `by: "admin"`, `actor`, `user_id?`, `count` |

No event contains a token, assertion, credential, `jti` or digest.
