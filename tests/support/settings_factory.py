"""Settings fixtures for the IG capability sets (conformance.html#capability-sets)."""

from __future__ import annotations

from typing import Final

from fracm.config import (
    AssociatedEndpoint,
    AuthorizationServerSettings,
    FhirEndpointSettings,
    RegistrationSettings,
)
from fracm.fhir import FhirVersion
from fracm.scopes import ParseOptions, parse_scopes

AUTH: Final = "https://auth.example.org"
FHIR: Final = "https://ehr.example.org/fhir"

CAPABILITY_SETS: Final[dict[str, frozenset[str]]] = {
    "patient-standalone": frozenset(
        {
            "launch-standalone",
            "client-public",
            "client-confidential-symmetric",
            "context-standalone-patient",
            "permission-patient",
        }
    ),
    "patient-ehr": frozenset(
        {
            "launch-ehr",
            "client-public",
            "client-confidential-symmetric",
            "context-ehr-patient",
            "permission-patient",
        }
    ),
    "clinician-standalone": frozenset(
        {
            "launch-standalone",
            "client-public",
            "client-confidential-symmetric",
            "permission-user",
            "permission-patient",
        }
    ),
    "clinician-ehr": frozenset(
        {
            "launch-ehr",
            "client-public",
            "client-confidential-symmetric",
            "context-ehr-patient",
            "context-ehr-encounter",
            "permission-user",
            "permission-patient",
        }
    ),
    "backend-services": frozenset({"client-confidential-asymmetric", "permission-v2"}),
}
"""The IG capability sets, plus a backend-services profile."""


def capability_set(name: str, *, base_url: str = FHIR) -> AuthorizationServerSettings:
    """Return settings for one capability set."""
    caps = CAPABILITY_SETS[name]
    launches = bool(caps & {"launch-ehr", "launch-standalone"})
    return AuthorizationServerSettings(
        token_endpoint=f"{AUTH}/token",
        authorization_endpoint=f"{AUTH}/authorize" if launches else None,
        capabilities=caps,
        backend_services_enabled=name == "backend-services",
        endpoints=(
            FhirEndpointSettings(
                base_url=base_url,
                scopes_supported=parse_scopes(
                    "system/*.rs" if name == "backend-services" else "launch/patient patient/*.rs"
                ),
            ),
        ),
    )


def two_endpoints() -> AuthorizationServerSettings:
    """Return an R4 and an R5 endpoint sharing one authorization server."""
    return AuthorizationServerSettings(
        issuer=AUTH,
        jwks_uri=f"{AUTH}/.well-known/jwks.json",
        token_endpoint=f"{AUTH}/token",
        authorization_endpoint=f"{AUTH}/authorize",
        capabilities=frozenset(
            {"launch-standalone", "client-public", "sso-openid-connect", "permission-patient"}
        ),
        endpoints=(
            FhirEndpointSettings(
                base_url="https://ehr.example.org/r4", scopes_supported=parse_scopes("patient/*.rs")
            ),
            FhirEndpointSettings(
                base_url="https://ehr.example.org/r5",
                fhir_version=FhirVersion.R5,
                scopes_supported=parse_scopes(
                    "patient/*.rs user/ActorDefinition.rs",
                    options=ParseOptions(fhir_version=FhirVersion.R5),
                ),
                capabilities=frozenset(
                    {"launch-standalone", "client-public", "sso-openid-connect", "permission-v2"}
                ),
            ),
        ),
    )


def full_featured() -> AuthorizationServerSettings:
    """Return settings matching the example in contracts/http-api.md §1."""
    return AuthorizationServerSettings(
        issuer=AUTH,
        jwks_uri=f"{AUTH}/.well-known/jwks.json",
        authorization_endpoint=f"{AUTH}/authorize",
        token_endpoint=f"{AUTH}/token",
        registration_endpoint=f"{AUTH}/register",
        backend_services_enabled=True,
        capabilities=frozenset(
            {
                "client-confidential-asymmetric",
                "client-confidential-symmetric",
                "client-public",
                "context-ehr-patient",
                "context-standalone-patient",
                "launch-ehr",
                "launch-standalone",
                "permission-offline",
                "permission-patient",
                "permission-v2",
                "sso-openid-connect",
            }
        ),
        registration=RegistrationSettings(enabled=True),
        endpoints=(
            FhirEndpointSettings(
                base_url=FHIR,
                scopes_supported=parse_scopes(
                    "openid fhirUser launch launch/patient offline_access patient/*.rs system/*.rs"
                ),
            ),
        ),
    )


def with_optional_fields() -> AuthorizationServerSettings:
    """Return settings exercising every optional discovery field."""
    return AuthorizationServerSettings(
        token_endpoint=f"{AUTH}/token",
        introspection_endpoint=f"{AUTH}/introspect",
        revocation_endpoint=f"{AUTH}/revoke",
        management_endpoint=f"{AUTH}/manage",
        capabilities=frozenset({"client-public", "smart-app-state", "https://example.org/cap"}),
        endpoints=(
            FhirEndpointSettings(
                base_url=FHIR,
                user_access_brand_bundle="https://ehr.example.org/brands.json",
                user_access_brand_identifier={
                    "system": "urn:ietf:rfc:3986",
                    "value": "https://ehr.example.org",
                },
                associated_endpoints=(
                    AssociatedEndpoint(
                        url="https://state.example.org/fhir", capabilities=("smart-app-state",)
                    ),
                ),
                extensions={"__darkMode": True, "https://example.org/ext": {"a": 1}},
            ),
        ),
    )
