from __future__ import annotations

import json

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
    "capabilities": [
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
    assert doc["capabilities"] == sorted(CAPABILITY_SETS[name])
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
