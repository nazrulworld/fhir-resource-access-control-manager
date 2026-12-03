from __future__ import annotations

import json
from typing import cast

import pytest

from fracm.discovery import build_smart_configuration
from tests.support.settings_factory import (
    CAPABILITY_SETS,
    capability_set,
    full_featured,
    two_endpoints,
    with_optional_fields,
)

CONTRACT_EXAMPLE = {
    "issuer": "https://auth.example.org",
    "jwks_uri": "https://auth.example.org/.well-known/jwks.json",
    "authorization_endpoint": "https://auth.example.org/authorize",
    "token_endpoint": "https://auth.example.org/token",
    "registration_endpoint": "https://auth.example.org/register",
    "grant_types_supported": ["authorization_code", "client_credentials", "refresh_token"],
    "token_endpoint_auth_methods_supported": ["client_secret_basic", "none", "private_key_jwt"],
    "token_endpoint_auth_signing_alg_values_supported": ["ES384", "RS384"],
    "response_types_supported": ["code"],
    "scopes_supported": [
        "openid",
        "fhirUser",
        "launch",
        "launch/patient",
        "offline_access",
        "patient/*.rs",
        "system/*.rs",
    ],
    "code_challenge_methods_supported": ["S256"],
    "authorization_response_iss_parameter_supported": True,
    "capabilities": [
        "authorize-post",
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
    ],
}


def test_full_featured_matches_contract_example() -> None:
    settings = full_featured()
    doc = build_smart_configuration(settings, settings.endpoints[0])
    assert json.dumps(doc, sort_keys=True) == json.dumps(CONTRACT_EXAMPLE, sort_keys=True)


@pytest.mark.parametrize("name", sorted(CAPABILITY_SETS))
def test_capability_sets(name: str) -> None:
    settings = capability_set(name)
    doc = build_smart_configuration(settings, settings.endpoints[0])
    assert None not in doc.values()
    launches = bool(CAPABILITY_SETS[name] & {"launch-ehr", "launch-standalone"})
    expected = set(CAPABILITY_SETS[name])
    if launches:
        expected.add("authorize-post")
    assert doc["capabilities"] == sorted(expected)
    assert ("authorization_response_iss_parameter_supported" in doc) is launches
    assert doc["code_challenge_methods_supported"] == ["S256"]
    assert "issuer" not in doc
    assert "registration_endpoint" not in doc
    if name == "backend-services":
        assert doc["grant_types_supported"] == ["client_credentials"]
        assert "authorization_endpoint" not in doc
        assert doc["token_endpoint_auth_signing_alg_values_supported"] == ["ES384", "RS384"]
    else:
        assert doc["grant_types_supported"] == ["authorization_code"]
        assert "token_endpoint_auth_signing_alg_values_supported" not in doc


def test_optional_fields_and_extensions() -> None:
    settings = with_optional_fields()
    doc = build_smart_configuration(settings, settings.endpoints[0])
    assert doc["introspection_endpoint"] == "https://auth.example.org/introspect"
    assert doc["revocation_endpoint"] == "https://auth.example.org/revoke"
    assert doc["management_endpoint"] == "https://auth.example.org/manage"
    assert doc["user_access_brand_bundle"] == "https://ehr.example.org/brands.json"
    assert doc["user_access_brand_identifier"] == {
        "system": "urn:ietf:rfc:3986",
        "value": "https://ehr.example.org",
    }
    assert doc["associated_endpoints"] == [
        {"url": "https://state.example.org/fhir", "capabilities": ["smart-app-state"]}
    ]
    assert doc["__darkMode"] is True
    assert doc["https://example.org/ext"] == {"a": 1}
    assert "smart_app_state_endpoint" not in doc
    assert "scopes_supported" not in doc
    assert "grant_types_supported" in doc


def test_two_endpoints_differ_only_where_configured() -> None:
    settings = two_endpoints()
    r4, r5 = (build_smart_configuration(settings, e) for e in settings.endpoints)
    for key in ("issuer", "token_endpoint", "authorization_endpoint", "jwks_uri"):
        assert r4[key] == r5[key]
    assert r4["scopes_supported"] == ["patient/*.rs"]
    assert r5["scopes_supported"] == ["patient/*.rs", "user/ActorDefinition.rs"]
    assert "permission-v2" in r5["capabilities"]  # type: ignore[operator]
    assert "permission-patient" in r4["capabilities"]  # type: ignore[operator]


def test_no_authorize_post_without_authorization_endpoint() -> None:
    settings = capability_set("clinician-standalone").model_copy(
        update={"authorization_endpoint": None}
    )
    doc = build_smart_configuration(settings, settings.endpoints[0])
    assert "authorize-post" not in cast("list[str]", doc["capabilities"])
    assert "authorization_response_iss_parameter_supported" not in doc


def test_backend_services_advertising() -> None:
    """US4-1: backend services enabled or disabled (feature 004)."""
    settings = full_featured()
    enabled = build_smart_configuration(settings, settings.endpoints[0])
    assert "client_credentials" in cast("list[str]", enabled["grant_types_supported"])
    assert "private_key_jwt" in cast("list[str]", enabled["token_endpoint_auth_methods_supported"])
    assert {"RS384", "ES384"} <= set(
        cast("list[str]", enabled["token_endpoint_auth_signing_alg_values_supported"])
    )
    assert "client-confidential-asymmetric" in cast("list[str]", enabled["capabilities"])
    assert "system/*.rs" in cast("list[str]", enabled["scopes_supported"])
    off = settings.model_copy(update={"backend_services_enabled": False})
    disabled = build_smart_configuration(off, off.endpoints[0])
    assert "client_credentials" not in cast("list[str]", disabled["grant_types_supported"])


def test_introspection_and_revocation_endpoints_only_when_configured() -> None:
    """US4-2: the endpoint fields appear exactly when the URLs are configured."""
    settings = full_featured()
    absent = build_smart_configuration(settings, settings.endpoints[0])
    assert "introspection_endpoint" not in absent
    assert "revocation_endpoint" not in absent
    both = settings.model_copy(
        update={
            "introspection_endpoint": "https://auth.example.org/introspect",
            "revocation_endpoint": "https://auth.example.org/revoke",
        }
    )
    present = build_smart_configuration(both, both.endpoints[0])
    assert present["introspection_endpoint"] == "https://auth.example.org/introspect"
    assert present["revocation_endpoint"] == "https://auth.example.org/revoke"
