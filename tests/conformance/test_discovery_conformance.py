"""Conformance tests for SMART App Launch v2.2.0 discovery (conformance.html)."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import pytest

from fracm.config import AuthorizationServerSettings, ConfigurationError, FhirEndpointSettings
from fracm.discovery import build_smart_configuration

if TYPE_CHECKING:
    from pydantic import JsonValue

from tests.support.settings_factory import (
    CAPABILITY_SETS,
    capability_set,
    full_featured,
    with_optional_fields,
)

URL_FIELDS = (
    "issuer",
    "jwks_uri",
    "authorization_endpoint",
    "token_endpoint",
    "registration_endpoint",
    "management_endpoint",
    "introspection_endpoint",
    "revocation_endpoint",
    "user_access_brand_bundle",
)


def documents() -> list[dict[str, JsonValue]]:
    all_settings = [capability_set(n) for n in CAPABILITY_SETS]
    all_settings += [full_featured(), with_optional_fields()]
    return [build_smart_configuration(s, s.endpoints[0]) for s in all_settings]


@pytest.mark.smart("SMART-CONF-03")
def test_endpoint_urls_are_absolute() -> None:
    for doc in documents():
        for field in URL_FIELDS:
            if field in doc:
                assert str(doc[field]).startswith("https://"), field


@pytest.mark.smart("SMART-CONF-04")
def test_required_fields_present() -> None:
    for doc in documents():
        for field in (
            "token_endpoint",
            "grant_types_supported",
            "capabilities",
            "code_challenge_methods_supported",
        ):
            assert field in doc


@pytest.mark.smart("SMART-CONF-05")
def test_conditional_fields() -> None:
    full = documents()[len(CAPABILITY_SETS)]
    assert {"issuer", "jwks_uri", "authorization_endpoint"} <= set(full)
    with pytest.raises(ConfigurationError):
        AuthorizationServerSettings(
            token_endpoint="https://a.example.org/token",
            capabilities=frozenset({"client-public", "launch-standalone"}),
            endpoints=(FhirEndpointSettings(base_url="https://ehr.example.org"),),
        )


@pytest.mark.smart("SMART-CONF-06")
def test_pkce_methods() -> None:
    for doc in documents():
        assert doc["code_challenge_methods_supported"] == ["S256"]


@pytest.mark.smart("SMART-CONF-07")
def test_grant_types_follow_patterns() -> None:
    patient = build_smart_configuration(
        capability_set("patient-standalone"), capability_set("patient-standalone").endpoints[0]
    )
    backend = capability_set("backend-services")
    assert patient["grant_types_supported"] == ["authorization_code"]
    assert build_smart_configuration(backend, backend.endpoints[0])["grant_types_supported"] == [
        "client_credentials"
    ]


@pytest.mark.smart("SMART-CONF-08")
def test_scopes_supported_are_valid_smart_scopes() -> None:
    with pytest.raises(ConfigurationError, match="invalid scope"):
        AuthorizationServerSettings.model_validate(
            {
                "token_endpoint": "https://a.example.org/token",
                "capabilities": {"client-public"},
                "endpoints": [
                    {"base_url": "https://ehr.example.org", "scopes_supported": "patient/Nope.rs"}
                ],
            }
        )


@pytest.mark.smart("SMART-CONF-09")
def test_private_key_jwt_advertising() -> None:
    backend = capability_set("backend-services")
    doc = build_smart_configuration(backend, backend.endpoints[0])
    assert doc["token_endpoint_auth_methods_supported"] == ["private_key_jwt"]
    algs = cast("list[str]", doc["token_endpoint_auth_signing_alg_values_supported"])
    assert {"RS384", "ES384"} & set(algs)


@pytest.mark.smart("SMART-CONF-10")
@pytest.mark.smart("SMART-CONF-16")
@pytest.mark.parametrize("name", sorted(CAPABILITY_SETS))
def test_capabilities_conveyed(name: str) -> None:
    settings = capability_set(name)
    doc = build_smart_configuration(settings, settings.endpoints[0])
    # authorize-post is added automatically when fracm serves the authorization endpoint.
    conveyed = set(cast("list[str]", doc["capabilities"])) - {"authorize-post"}
    assert conveyed == CAPABILITY_SETS[name]


@pytest.mark.smart("SMART-CONF-12")
@pytest.mark.smart("SMART-CONF-13")
@pytest.mark.smart("SMART-CONF-14")
def test_associated_endpoints_brands_and_no_deprecated_field() -> None:
    doc = documents()[-1]
    assert "smart_app_state_endpoint" not in doc
    assert doc["associated_endpoints"] == [
        {"url": "https://state.example.org/fhir", "capabilities": ["smart-app-state"]}
    ]
    assert "user_access_brand_bundle" in doc
    assert "user_access_brand_identifier" in doc


@pytest.mark.smart("SMART-CONF-15")
def test_unconfigured_fields_are_omitted() -> None:
    settings = capability_set("patient-ehr")
    doc = build_smart_configuration(settings, settings.endpoints[0])
    for field in ("issuer", "jwks_uri", "registration_endpoint", "introspection_endpoint"):
        assert field not in doc
    assert None not in doc.values()
