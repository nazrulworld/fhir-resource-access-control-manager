---
myst:
  html_meta:
    description: "Parse SMART v1 and v2 scopes, decide whether a token allows a FHIR interaction, and negotiate the scopes a client is granted."
---
# Working with SMART scopes

## Purpose

{py:mod}`fracm.scopes` is the pure-Python core of fracm: it parses SMART scope strings, decides
whether granted scopes allow a FHIR interaction, and negotiates what a client may receive. The
authorization server and the guard both use it, and you can use it on its own: it imports
neither FastAPI nor SQLAlchemy.

## Prerequisites

Only the package. No database or server is needed.

## Example

Parse a scope string. Invalid scopes do not raise: they are reported as issues, and the valid
ones are kept.

```{doctest}
>>> from fracm.scopes import parse_scopes
>>> scopes = parse_scopes("launch/patient openid fhirUser patient/*.rs offline_access")
>>> sorted(str(scope) for scope in scopes.scopes)
['fhirUser', 'launch/patient', 'offline_access', 'openid', 'patient/*.rs']
>>> broken = parse_scopes("patient/Observation.xyz patient/Patient.read")
>>> [str(scope) for scope in broken.scopes]
['patient/Patient.read']
>>> broken.errors[0].message
"permissions must be letters from 'cruds'"
```

Decide whether a token allows an interaction. Granular scopes (SMART v2 `?param` scopes)
allow the request only with constraints the FHIR server must apply:

```{doctest}
>>> from fracm.scopes import Interaction, ScopeContext, check_access
>>> lab = "http://terminology.hl7.org/CodeSystem/observation-category|laboratory"
>>> granted = parse_scopes(f"patient/Observation.rs?category={lab}")
>>> decision = check_access(
...     granted,
...     context=ScopeContext.PATIENT,
...     interaction=Interaction.SEARCH_TYPE,
...     resource_type="Observation",
... )
>>> decision.outcome
<AccessOutcome.ALLOW_WITH_CONSTRAINTS: 'allow-with-constraints'>
>>> [sorted(c.value for c in option) for option in decision.alternatives]
[['http://terminology.hl7.org/CodeSystem/observation-category|laboratory']]
>>> check_access(
...     granted, context=ScopeContext.PATIENT, interaction=Interaction.CREATE,
...     resource_type="Observation",
... ).outcome
<AccessOutcome.DENY: 'deny'>
```

Negotiate a request against what a client is allowed. The result says what was dropped and
why, and which launch context the grant needs:

```{doctest}
>>> from fracm.scopes import negotiate
>>> result = negotiate("patient/*.cruds offline_access", allowed=parse_scopes("patient/*.rs offline_access"))
>>> result.scope_string
'offline_access patient/*.rs'
>>> result.dropped[0].code
<ReasonCode.PERMISSIONS_REDUCED_BY_CLIENT_POLICY: 'permissions-reduced-by-client-policy'>
>>> result.requirements.patient
True
```

Render scopes in SMART v2 syntax:

```{doctest}
>>> from fracm.scopes import ScopeSyntax, render_scopes
>>> render_scopes(parse_scopes("patient/Observation.read user/*.write"), syntax=ScopeSyntax.V2)
'patient/Observation.rs user/*.cud'
```

## Configuration

- {py:class}`~fracm.scopes.ParseOptions`: the FHIR version whose resource types are valid,
  whether to check them, and limits on the number and length of scopes.
- {py:class}`~fracm.scopes.NegotiationOptions`: the {py:class}`~fracm.scopes.NegotiationPolicy`
  (lenient by default: unknown or excessive scopes are reduced, not refused), whether to prefer
  `offline_access` over `online_access`, and the FHIR version.
- The scopes an endpoint advertises are {py:attr}`fracm.config.FhirEndpointSettings.scopes_supported`.

## Security considerations

- Scope checks fail closed: an interaction no scope covers is
  `AccessOutcome.DENY`, and one that cannot be decided from the scopes
  alone is `AccessOutcome.NOT_DETERMINABLE`, never allowed.
- `ALLOW_WITH_CONSTRAINTS` is only safe if the constraints are applied to the data. The
  {doc}`guard <guard>` enforces this with required constraints you must acknowledge.
- `patient/` scopes reach only the launch patient's compartment. Shared resource types such as
  `Medication` are readable only when a scope names them explicitly.

## Specification references

- {spec}`scopes-and-launch-context.html`: scope syntax, v1 and v2, granular scopes, launch
  context.

## Next steps

- {doc}`authorization-server`: how scopes are negotiated during a launch.
- {doc}`guard`: how a FHIR server enforces them.
