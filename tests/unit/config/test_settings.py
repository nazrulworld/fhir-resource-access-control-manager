from __future__ import annotations

from datetime import timedelta
from typing import cast

import pytest
from pydantic import ValidationError

from fracm.config import (
    OPEN_PROFILE,
    AuthorizationServerSettings,
    ConfigurationError,
    FhirEndpointSettings,
    PolicyProfile,
    RegistrationSettings,
    TrustedIssuer,
    normalize_base_url,
)
from fracm.fhir import FhirVersion
from fracm.oauth import ClientType
from fracm.scopes import parse_scopes

TOKEN = "https://auth.example.org/token"
AUTHZ = "https://auth.example.org/authorize"
FHIR = "https://ehr.example.org/fhir"


def make(**kwargs: object) -> AuthorizationServerSettings:
    data: dict[str, object] = {
        "token_endpoint": TOKEN,
        "capabilities": {"client-public"},
        "endpoints": [FhirEndpointSettings(base_url=FHIR)],
    }
    data.update(kwargs)
    return AuthorizationServerSettings.model_validate(data)


def problems(**kwargs: object) -> tuple[str, ...]:
    with pytest.raises(ConfigurationError) as info:
        make(**kwargs)
    return info.value.problems


def test_minimal_valid() -> None:
    s = make()
    endpoint = s.endpoints[0]
    assert s.grant_types_supported(endpoint) == ()
    assert s.token_endpoint_auth_methods_supported(endpoint) == ("none",)
    assert s.code_challenge_methods_supported == ("S256",)
    assert s.endpoint_for("https://EHR.example.org/fhir/") is endpoint
    assert s.endpoint_for("https://other.example.org") is None
    assert endpoint.path == "/fhir"
    assert endpoint.fhir_version is FhirVersion.R4


def test_normalize_base_url() -> None:
    assert normalize_base_url(" HTTPS://EHR.Example.org/apis/FHIR/?x=1#f ") == (
        "https://ehr.example.org/apis/FHIR"
    )


@pytest.mark.smart("SMART-CONF-05")
@pytest.mark.parametrize(
    ("kwargs", "fragment"),
    [
        cast("tuple[dict[str, object], str]", case)
        for case in [
            ({"capabilities": {"client-public", "launch-ehr"}}, "require authorization_endpoint"),
            ({"capabilities": {"client-public", "sso-openid-connect"}}, "requires issuer"),
            ({"capabilities": {"client-public", "sso-openid-connect"}}, "requires jwks_uri"),
            (
                {
                    "capabilities": {"client-confidential-asymmetric"},
                    "token_endpoint_auth_signing_alg_values_supported": ("RS256",),
                },
                "requires RS384 or ES384",
            ),
            ({"backend_services_enabled": True}, "backend_services_enabled requires"),
            ({"capabilities": {"client-public", "my-cap"}}, "must be absolute URIs"),
            ({"capabilities": set[str]()}, "at least one client-* capability"),
            ({"token_endpoint": "http://auth.example.org/token"}, "absolute https URL"),
            (
                {"registration": RegistrationSettings(enabled=True)},
                "requires registration_endpoint",
            ),
            ({"extra_grant_types": ("client_credentials",)}, "derived from capabilities"),
            ({"extra_auth_methods": ("private_key_jwt",)}, "derived from capabilities"),
            (
                {"extra_auth_methods": ("client_secret_post",)},
                "requires client-confidential-symmetric",
            ),
            ({"response_types_supported": ("code", "token")}, "exactly ['code']"),
            (
                {"token_endpoint_auth_signing_alg_values_supported": ("HS256",)},
                "unsupported signing",
            ),
        ]
    ],
)
def test_single_problems(kwargs: dict[str, object], fragment: str) -> None:
    assert any(fragment in p for p in problems(**kwargs))


def test_all_problems_reported_together() -> None:
    found = problems(
        token_endpoint="http://x/token",
        capabilities={"launch-ehr", "client-public"},
        endpoints=[
            FhirEndpointSettings.model_validate(
                {
                    "base_url": "https://EHR.example.org/fhir/",
                    "scopes_supported": "patient/Foo.rs",
                    "extensions": {"issuer": "x"},
                }
            ),
            FhirEndpointSettings(base_url=FHIR),
        ],
    )
    joined = "\n".join(found)
    for fragment in (
        "absolute https URL",
        "require authorization_endpoint",
        "invalid scope 'patient/Foo.rs'",
        "collides with a standard discovery field",
        "duplicate base_url",
    ):
        assert fragment in joined
    assert str(ConfigurationError(found)).startswith("invalid configuration:")


def test_http_loopback_allowed_only_when_enabled() -> None:
    local = {"token_endpoint": "http://localhost:8000/token"}
    assert problems(**local)
    s = make(**local, allow_http_loopback=True)
    assert s.token_endpoint.startswith("http://")
    assert problems(token_endpoint="http://example.org/token", allow_http_loopback=True)


def test_base_url_and_brand_urls_are_checked() -> None:
    found = problems(
        endpoints=[
            FhirEndpointSettings(
                base_url="http://ehr.example.org/fhir", user_access_brand_bundle="ftp://x"
            )
        ]
    )
    assert len(found) == 2


@pytest.mark.smart("SMART-CONF-07")
def test_derived_grant_types() -> None:
    s = make(
        capabilities={
            "launch-standalone",
            "permission-offline",
            "client-confidential-asymmetric",
        },
        authorization_endpoint=AUTHZ,
        backend_services_enabled=True,
        extra_grant_types=("urn:ietf:params:oauth:grant-type:token-exchange",),
    )
    assert s.grant_types_supported(s.endpoints[0]) == (
        "authorization_code",
        "client_credentials",
        "refresh_token",
        "urn:ietf:params:oauth:grant-type:token-exchange",
    )
    online = make(capabilities={"client-public", "permission-online"})
    assert online.grant_types_supported(online.endpoints[0]) == ("refresh_token",)
    ehr = make(capabilities={"client-public", "launch-ehr"}, authorization_endpoint=AUTHZ)
    assert ehr.grant_types_supported(ehr.endpoints[0]) == ("authorization_code",)


def test_derived_auth_methods_and_extras() -> None:
    s = make(
        capabilities={
            "client-public",
            "client-confidential-symmetric",
            "client-confidential-asymmetric",
        },
        extra_auth_methods=("client_secret_post",),
    )
    assert s.token_endpoint_auth_methods_supported(s.endpoints[0]) == (
        "client_secret_basic",
        "client_secret_post",
        "none",
        "private_key_jwt",
    )


def test_endpoint_capability_override() -> None:
    s = make(
        endpoints=[
            FhirEndpointSettings(base_url=FHIR),
            FhirEndpointSettings(
                base_url="https://ehr.example.org/r5",
                capabilities=frozenset({"client-confidential-symmetric"}),
                fhir_version=FhirVersion.R5,
                scopes_supported=parse_scopes("openid"),
            ),
        ]
    )
    r4, r5 = s.endpoints
    assert s.token_endpoint_auth_methods_supported(r4) == ("none",)
    assert s.token_endpoint_auth_methods_supported(r5) == ("client_secret_basic",)
    assert r5.scopes_supported is not None
    assert len(r5.scopes_supported) == 1


def test_registration_problems() -> None:
    found = problems(
        registration_endpoint="https://auth.example.org/register",
        registration=RegistrationSettings(
            enabled=True,
            open_profile="missing",
            trusted_statement_issuers=(
                TrustedIssuer(iss="https://issuer.example.org", algorithms=("none",)),
                TrustedIssuer(
                    iss="https://two.example.org",
                    jwks={"keys": []},
                    jwks_uri="https://two.example.org/jwks",
                    profile="nope",
                ),
            ),
            profiles={
                "default": PolicyProfile.model_validate({"scope_ceiling": "patient/Foo.rs"}),
                "bad-aud": PolicyProfile.model_validate(
                    {"audience_ceiling": ["https://unknown.example.org/"]}
                ),
            },
        ),
    )
    joined = "\n".join(found)
    assert "profile 'missing' is not defined" in joined
    assert "profile 'nope' is not defined" in joined
    assert joined.count("set exactly one of jwks and jwks_uri") == 2
    assert "unsupported algorithms ['none']" in joined
    assert "invalid scope 'patient/Foo.rs'" in joined
    assert "unknown audience 'https://unknown.example.org'" in joined


def test_valid_registration_and_profiles() -> None:
    s = make(
        registration_endpoint="https://auth.example.org/register",
        registration=RegistrationSettings(
            enabled=True,
            trusted_statement_issuers=(
                TrustedIssuer(
                    iss="https://issuer.example.org", jwks_uri="https://issuer.example.org/jwks"
                ),
            ),
        ),
    )
    assert s.registration.profiles["open"] is OPEN_PROFILE
    assert OPEN_PROFILE.client_types == frozenset({ClientType.PUBLIC})
    normalized = PolicyProfile.model_validate({"audience_ceiling": [FHIR + "/"]})
    assert normalized.audience_ceiling == frozenset({FHIR})
    assert PolicyProfile(secret_lifetime=timedelta(days=1)).secret_lifetime == timedelta(days=1)
    assert PolicyProfile(audience_ceiling=None).audience_ceiling is None


def test_openid_connect_complete() -> None:
    s = make(
        capabilities={"client-public", "sso-openid-connect"},
        issuer="https://auth.example.org",
        jwks_uri="https://auth.example.org/jwks",
    )
    assert s.issuer == "https://auth.example.org"


def test_scopes_supported_parsed_against_endpoint_version() -> None:
    r5 = FhirEndpointSettings.model_validate(
        {"base_url": FHIR, "fhir_version": "R5", "scopes_supported": "patient/ActorDefinition.r"}
    )
    assert r5.scopes_supported is not None
    assert not r5.scopes_supported.errors
    r4 = FhirEndpointSettings.model_validate(
        {"base_url": FHIR, "scopes_supported": "patient/ActorDefinition.r"}
    )
    assert r4.scopes_supported is not None
    assert r4.scopes_supported.errors


def test_endpoint_rejects_non_mapping_input() -> None:
    with pytest.raises(ValidationError):
        FhirEndpointSettings.model_validate("https://ehr.example.org/fhir")
