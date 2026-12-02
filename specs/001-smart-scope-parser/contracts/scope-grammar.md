# Contract: Accepted Scope Grammar (ABNF)

This is the grammar `fracm.scopes` accepts, based on SMART App Launch v2.2.0 and RFC 6749 §3.3.

```abnf
scope-string    = [ scope-token *( 1*SP scope-token ) ]     ; other whitespace: warning
scope-token     = 1*( %x21 / %x23-5B / %x5D-7E )            ; RFC 6749 §3.3 NQCHAR

; --- classification (first match wins, after URI-prefix normalisation) ---
smart-scope     = resource-scope / launch-scope / identity-scope / refresh-scope
                / custom-scope

resource-scope  = context "/" res-type "." ( v2-perms [ "?" constraints ] / v1-perms )
context         = "patient" / "user" / "system"
res-type        = "*" / UPALPHA *ALPHA                      ; validated against FhirVersion
v2-perms        = ( "c" ["r"] ["u"] ["d"] ["s"] )           ; non-empty in-order subsequence
                / ( "r" ["u"] ["d"] ["s"] ) / ( "u" ["d"] ["s"] ) / ( "d" ["s"] ) / "s"
v1-perms        = "read" / "write" / "*"
constraints     = constraint *( "&" constraint )
constraint      = param-name "=" param-value                ; both non-empty, pct-decoded once
param-name      = 1*( ALPHA / DIGIT / "-" / "_" / "." / ":" )
param-value     = 1*( NQCHAR except "&" )

launch-scope    = "launch" [ "/" launch-type [ "?role=" role ] ]
launch-type     = LOALPHA *( LOALPHA / DIGIT )
role            = absolute-URI / ig-defined-role-name

identity-scope  = "openid" / "fhirUser" / "profile"
refresh-scope   = "offline_access" / "online_access"
custom-scope    = "__" 1*NQCHAR / absolute-URI              ; not a SMART/OIDC URI form

; --- URI forms (normalised to the short form before classification) ---
smart-uri       = "http://smarthealthit.org/fhir/scopes/" resource-scope / launch-scope
oidc-uri        = "http://openid.net/specs/openid-connect-core-1_0#" identity-scope
```

Any token that matches `scope-token` but none of the forms above is an `UnrecognizedScope`
(FR-014b). Any token that does not match `scope-token` produces the issue `invalid-characters`.

A string that has a resource-scope shape but breaks one of these rules gets a specific reason
code (research R3). For example, `patient/Observation.sr` produces `permissions-out-of-order` and
not `unrecognized-scope`.
