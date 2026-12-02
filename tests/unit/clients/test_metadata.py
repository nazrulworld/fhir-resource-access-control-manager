from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING

import pytest

from fracm.clients import (
    ClientStatus,
    ClientType,
    ClientValidationError,
    TokenEndpointAuthMethod,
    apply_merge_patch,
    client_to_metadata,
    draft_from_metadata,
    validate_client,
)
from tests.support.clients import R4, REDIRECT, registry_settings
from tests.support.keys import public_jwks, rsa_key

if TYPE_CHECKING:
    from pydantic import JsonValue

NOW = datetime(2026, 12, 2, tzinfo=UTC)


def test_round_trip_public_client() -> None:
    metadata: dict[str, JsonValue] = {
        "redirect_uris": [REDIRECT],
        "scope": "launch/patient patient/*.rs",
        "client_name": "Demo",
        "client_name#de": "Demo DE",
        "logo_uri": "https://app.example.org/logo.png",
        "contacts": ["ops@example.org"],
        "software_id": "sw-1",
        "fhir_audiences": [R4],
        "launch_uri": "https://app.example.org/launch",
        "x-custom": {"nested": True},
        "response_types": ["code"],
        "software_statement": "ignored-by-mapping",
    }
    draft = draft_from_metadata(metadata)
    assert draft.client_type is ClientType.PUBLIC
    assert draft.allowed_audiences == (R4,)
    assert "software_statement" not in draft.metadata
    client = validate_client(draft, registry_settings(), now=NOW)
    out = client_to_metadata(client)
    assert out["token_endpoint_auth_method"] == "none"
    assert out["response_types"] == ["code"]
    assert out["client_name#de"] == "Demo DE"
    assert out["x-custom"] == {"nested": True}
    assert out["fhir_audiences"] == [R4]
    assert "status" not in out
    admin = client_to_metadata(client, admin=True)
    assert admin["status"] == "active"
    assert admin["version"] == 1
    assert admin["client_type"] == "public"
    assert "client_secret_expires_at" not in admin


@pytest.mark.parametrize(
    ("metadata", "expected"),
    [
        ({"token_endpoint_auth_method": "client_secret_basic"}, ClientType.CONFIDENTIAL_SYMMETRIC),
        ({"token_endpoint_auth_method": "private_key_jwt"}, ClientType.CONFIDENTIAL_ASYMMETRIC),
        ({"jwks_uri": "https://keys.example.org/jwks"}, ClientType.CONFIDENTIAL_ASYMMETRIC),
        ({"client_type": "confidential-symmetric"}, ClientType.CONFIDENTIAL_SYMMETRIC),
        ({}, ClientType.PUBLIC),
    ],
)
def test_client_type_derivation(metadata: dict[str, object], expected: ClientType) -> None:
    assert draft_from_metadata(metadata).client_type is expected  # type: ignore[arg-type]


def test_forced_type_and_status() -> None:
    draft = draft_from_metadata(
        {"status": "disabled"}, client_type=ClientType.CONFIDENTIAL_ASYMMETRIC
    )
    assert draft.client_type is ClientType.CONFIDENTIAL_ASYMMETRIC
    assert draft.status is ClientStatus.DISABLED


@pytest.mark.parametrize(
    "metadata",
    [
        {"client_secret": "x"},
        {"registration_access_token": "x"},
        {"scope": 5},
        {"redirect_uris": "https://a.example.org"},
        {"redirect_uris": [1]},
        {"token_endpoint_auth_method": "tls_client_auth"},
        {"client_type": 3},
        {"jwks": "not-an-object"},
        {"response_types": ["token"]},
    ],
)
def test_invalid_metadata(metadata: dict[str, object]) -> None:
    with pytest.raises(ClientValidationError):
        draft_from_metadata(metadata)  # type: ignore[arg-type]


def test_symmetric_and_asymmetric_metadata() -> None:
    settings = registry_settings()
    asym = validate_client(
        draft_from_metadata(
            {
                "token_endpoint_auth_method": "private_key_jwt",
                "grant_types": ["client_credentials"],
                "scope": "system/*.rs",
                "jwks": public_jwks(rsa_key()),
                "token_endpoint_auth_signing_alg": "RS384",
            }
        ),
        settings,
        now=NOW,
    )
    out = client_to_metadata(asym)
    assert "response_types" not in out
    assert "redirect_uris" not in out
    assert out["jwks"] == public_jwks(rsa_key())
    sym = validate_client(
        draft_from_metadata(
            {"redirect_uris": [REDIRECT], "token_endpoint_auth_method": "client_secret_basic"}
        ),
        settings,
        now=NOW,
        secret_expires_at=NOW,
    )
    assert client_to_metadata(sym, admin=True)["client_secret_expires_at"] == int(NOW.timestamp())
    assert sym.token_endpoint_auth_method is TokenEndpointAuthMethod.CLIENT_SECRET_BASIC


def test_apply_merge_patch() -> None:
    target: JsonValue = {"a": 1, "b": {"c": 2, "d": 3}, "e": [1]}
    assert apply_merge_patch(target, {"a": None, "b": {"c": 9, "d": None}, "f": "x"}) == {
        "b": {"c": 9},
        "e": [1],
        "f": "x",
    }
    assert apply_merge_patch(target, ["replace"]) == ["replace"]
    assert apply_merge_patch("scalar", {"a": 1}) == {"a": 1}
