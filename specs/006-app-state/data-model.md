# Data Model: App State (006)

All App State types are **experimental** (constitution Principle I); their docstrings say so.

## 1. StateCode

| Field | Type | Rules |
|---|---|---|
| system | str | absolute URI, non-empty, no `|` |
| code | str | non-empty, no `|` |

Parsed from and rendered as `system|code`. Equality is exact (case-sensitive) (FR-006).

## 2. AppStateRecord (stored)

| Field | Type | Rules |
|---|---|---|
| id | str | server-assigned, FHIR id (`[A-Za-z0-9\-.]{1,64}`), random (uuid4 hex) |
| version | int | starts at 1, +1 per update; `meta.versionId` = `str(version)`; ETag `W/"<version>"` |
| code | StateCode | from `code.coding[0]`; never changes (FR-004) |
| subject | str \| None | absolute reference `{aud}/{Type}/{id}`; None = global; never changes |
| resource | JSON object | the stored `Basic` exactly as sent plus server fields (`id`, `meta.versionId`, `meta.lastUpdated`) |
| last_updated | datetime (UTC) | set on create and update |

Validation of an incoming body (create/update, FR-007–FR-010), in order, first failure wins:

1. Size ≤ `max_body_bytes` (≥ 262 144) → else 413.
2. JSON object with `resourceType == "Basic"` → else 400 `invalid`.
3. Top-level keys ⊆ {`resourceType`, `id`, `meta`, `code`, `subject`, `extension`} → else 400.
4. Create: no `id`, no `meta.versionId` → else 400. Update: `id` equals the URL id → else 412.
5. `code.coding` has exactly one Coding with string `system` and `code` → else 400.
6. `subject` absent, or `{"reference": <absolute URL>}` whose base is the token audience and type
   is supported → else 400 (shape) / 403 (not reachable, see §5).
7. `extension` absent or a list of `{url: absolute URI, valueString: str}` (unless the deployment
   allows more types) → else 400.
8. Update: stored code and subject equal the body's → else 412.

## 3. StateCodeTrust (client registry, admin-only)

| Field | Type | Rules |
|---|---|---|
| system | str \| None | exact absolute URI; None when `system_origin` is set |
| system_origin | str \| None | origin `scheme://host[:port]` (scheme and host lower-cased, default ports dropped); matches every `system` with exactly that origin; exactly one of `system` / `system_origin` is set |
| code | str \| None | None = every code |
| contexts | frozenset[TrustContext] | non-empty subset of {`patient`, `user`, `global`} |

`matches(code, context)`: `context in contexts`, and (`system == code.system` or
`origin(code.system) == system_origin`), and (`self.code is None` or `self.code == code.code`).
`origin()` parses the URI; a system that is not an absolute http(s) URL has no origin.

Stored on `Client.app_state_trust: tuple[StateCodeTrust, ...]` (default empty), JSON column
`app_state_trust` on `fracm_client`. Settable only through the administrative API
(`ClientService.update(..., app_state_trust=...)`, `admin_router`); RFC 7591 registration and
self-update ignore/reject it (like `pre_authorized`).

**Effective trust** (`trust.effective_trust(client)`):
- non-empty `app_state_trust` → exactly that;
- empty → origin default: if all redirect URIs (or, for backend services without redirect URIs,
  `jwks_uri`) share one origin `O`, then `StateCodeTrust(system=None, system_origin=O,
  code=None, contexts={patient, user})`; otherwise nothing.

## 4. AppStateSettings (`fracm.config`, experimental)

| Field | Type | Default | Rules |
|---|---|---|---|
| enabled | bool | False | |
| url | str \| None | None | absolute URL of the App State base when mounted at its own address; None = mounted under the FHIR base (`mount="fhir-base"`) |
| fhir_base_urls | tuple[str, ...] | () = all server endpoints | each must be a configured endpoint |
| max_body_bytes | int | 262 144 | ≥ 262 144 |
| max_records_per_subject | int | 100 | ≥ 1 |
| max_global_records | int | 100 | ≥ 1 |
| subject_types | frozenset[str] | {Patient, Practitioner, PractitionerRole, RelatedPerson, Person} | must include the five |
| extension_value_types | frozenset[str] | {valueString} | must include valueString |
| retention_grace | timedelta | 30 days | ≥ 0 |

Lives on `AuthorizationServerSettings.app_state`.

## 5. Access decision

Inputs: validated token, interaction, StateCode, subject (from the query, the body, or — for
update/delete — the stored record).

1. Context: subject None → `global`; subject == `{aud}/Patient/{launch.patient}` → `patient`;
   subject == absolute(`fhirUser`) → `user`; else → refuse.
2. Trust: some effective-trust entry matches the code (system equal, code equal or None) and
   contains the context → else refuse.
3. Scope: `check_access(scopes, context=PATIENT if patient else USER, interaction, "Basic")`
   allows; with constraints, one alternative is exactly `{code=<system|code>}` → else refuse.
4. Create only: cap (§6).

Refusal for 1–3 decided from the request → 403 fixed message `app-state-forbidden`.
For update/delete the stored record's code/subject are checked after lookup; unreachable or
missing → 412 (FR-015).

## 6. Cap and retention state

- Count = stored records with the same subject (or global) whose code matches effective trust in
  that context. Count ≥ cap → 422 `business-rule`.
- `count` and `cleanup` evaluate trust with `StateCodeTrust.matches`. SQL stores filter exact
  systems in SQL and origin entries with `code_system = '<origin>' OR code_system LIKE
  '<origin>/%'` (`%`/`_` escaped), then re-check every candidate with `matches` in Python, so
  `https://a.example.org.evil.com|x` never matches origin `https://a.example.org`.
- `fracm_app_state_orphan(code_system, code_value, orphaned_since)`: written by
  `cleanup`. Transitions per distinct stored code: trusted → (no trust seen) mark
  `orphaned_since=now` → (trusted again) delete mark → (now − orphaned_since ≥ grace) delete the
  code's records and the mark.

## 7. AppStateEvent

| Field | Type |
|---|---|
| type | `created` \| `updated` \| `deleted` \| `searched` \| `refused` |
| occurred_at | datetime |
| client_id | str \| None |
| user | str \| None (`sub`) |
| interaction | `create` \| `update` \| `delete` \| `search` |
| code | str (`system|code`) \| None |
| subject_type | str \| None (type only, never the id) |
| context | `patient` \| `user` \| `global` \| None |
| reason | str \| None (fixed reason code) |

Never extension values, subject ids, tokens, `jti` or digests.

## 8. Database (migration `0006_app_state`)

- `fracm_client.app_state_trust` JSON NOT NULL DEFAULT `[]`.
- `fracm_app_state`: `id` varchar(64) PK, `code_system` text, `code_value` text, `subject`
  text NULL, `version` int, `resource` JSON (JSONB on PostgreSQL), `last_updated`
  timestamptz; index `(code_system, code_value, subject)`.
- `fracm_app_state_orphan`: PK `(code_system, code_value)`, `orphaned_since` timestamptz.
