# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project
adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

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
