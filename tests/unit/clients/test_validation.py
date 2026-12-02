from __future__ import annotations

from datetime import UTC, datetime

import pytest

from fracm.clients import (
    ClientDraft,
    ClientStatus,
    ClientType,
    ClientValidationCode,
    ClientValidationError,
    GrantType,
    TokenEndpointAuthMethod,
    redirect_uri_problem,
    validate_client,
)
from fracm.scopes import negotiate, parse_scopes
from tests.support.clients import R4, R5, public_draft, registry_settings
from tests.support.keys import ec_key, public_jwk, public_jwks, rsa_key

NOW = datetime(2026, 12, 2, tzinfo=UTC)
C = ClientValidationCode
SETTINGS = registry_settings()


def codes(draft: ClientDraft, **kwargs: object) -> list[ClientValidationCode]:
    settings = kwargs.pop("settings", SETTINGS)
    with pytest.raises(ClientValidationError) as info:
        validate_client(draft, settings, now=NOW)  # type: ignore[arg-type]
    return [i.code for i in info.value.issues]


def asym(**overrides: object) -> ClientDraft:
    data: dict[str, object] = {
        "client_type": ClientType.CONFIDENTIAL_ASYMMETRIC,
        "grant_types": ("client_credentials",),
        "scope": "system/*.rs",
        "jwks": public_jwks(rsa_key()),
    }
    data.update(overrides)
    return ClientDraft(**data)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("uri", "code"),
    [
        ("/callback", C.INVALID_REDIRECT_URI),
        ("https:///nohost", C.INVALID_REDIRECT_URI),
        ("javascript:alert(1)", C.INVALID_REDIRECT_URI),
        ("https://app.example.org/cb#frag", C.REDIRECT_URI_FRAGMENT),
        ("https://app.example.org/cb#", C.REDIRECT_URI_FRAGMENT),
        ("http://app.example.org/cb", C.REDIRECT_URI_INSECURE),
        ("https://*.example.org/cb", C.REDIRECT_URI_WILDCARD),
        ("https://app.example.org/cb", None),
        ("http://127.0.0.1:8765/cb", None),
        ("http://[::1]/cb", None),
        ("http://localhost/cb", None),
        ("com.example.app:/oauth2redirect", None),
    ],
)
def test_redirect_uri_rules(uri: str, code: ClientValidationCode | None) -> None:
    assert redirect_uri_problem(uri) == code


@pytest.mark.parametrize(
    ("draft", "expected"),
    [
        (public_draft(redirect_uris=("http://app.example.org/cb",)), C.REDIRECT_URI_INSECURE),
        (
            public_draft(token_endpoint_auth_method=TokenEndpointAuthMethod.PRIVATE_KEY_JWT),
            C.AUTH_METHOD_MISMATCH,
        ),
        (
            public_draft(grant_types=("client_credentials",), redirect_uris=()),
            C.BACKEND_REQUIRES_ASYMMETRIC,
        ),
        (public_draft(grant_types=("refresh_token",)), C.GRANT_TYPE_COMBINATION),
        (public_draft(grant_types=()), C.GRANT_TYPE_COMBINATION),
        (public_draft(grant_types=("implicit",)), C.INVALID_GRANT_TYPE),
        (public_draft(redirect_uris=()), C.MISSING_REDIRECT_URI),
        (public_draft(scope="patient/Observation.sr"), C.INVALID_SCOPE),
        (public_draft(scope="patient/Unknownthing.rs"), C.INVALID_SCOPE),
        (public_draft(allowed_audiences=("https://other.example.org/fhir",)), C.INVALID_AUDIENCE),
        (public_draft(launch_uri="http://app.example.org/launch"), C.INVALID_LAUNCH_URI),
        (public_draft(client_id="bad/id"), C.INVALID_CLIENT_ID),
        (public_draft(client_name="x" * 201), C.FIELD_TOO_LONG),
        (public_draft(metadata={"client_name#de": "x" * 201}), C.FIELD_TOO_LONG),
        (public_draft(metadata={"client_name#de": 5}), C.INVALID_FIELD),
        (public_draft(metadata={"contacts": ["a@example.org"] * 11}), C.FIELD_TOO_LONG),
        (public_draft(metadata={"contacts": "a@example.org"}), C.INVALID_FIELD),
        (
            public_draft(metadata={"logo_uri": "http://cdn.example.org/l.png"}),
            C.INVALID_METADATA_URI,
        ),
        (public_draft(metadata={"tos_uri#fr": 7}), C.INVALID_METADATA_URI),
        (public_draft(jwks_uri="https://keys.example.org/jwks"), C.KEYS_NOT_ALLOWED),
        (
            public_draft(
                client_type=ClientType.CONFIDENTIAL_SYMMETRIC,
                token_endpoint_auth_method=TokenEndpointAuthMethod.CLIENT_SECRET_POST,
            ),
            C.AUTH_METHOD_NOT_SUPPORTED,
        ),
        (
            asym(jwks=public_jwks(rsa_key()), jwks_uri="https://keys.example.org/jwks"),
            C.JWKS_AND_JWKS_URI,
        ),
        (asym(jwks=None), C.MISSING_KEYS),
        (asym(jwks={"keys": [{**public_jwk(rsa_key()), "d": "AAAA"}]}), C.PRIVATE_KEY_MATERIAL),
        (asym(jwks=public_jwks(ec_key("p256", "P-256"))), C.NO_USABLE_KEY),
        (asym(jwks=None, jwks_uri="https://10.1.2.3/jwks"), C.UNSAFE_JWKS_URI),
        (asym(token_endpoint_auth_signing_alg="HS256"), C.INVALID_SIGNING_ALG),
        (asym(scope="patient/*.rs"), C.BACKEND_SCOPE_NOT_SYSTEM),
    ],
)
def test_invalid_drafts(draft: ClientDraft, expected: ClientValidationCode) -> None:
    assert expected in codes(draft)


def test_all_issues_are_reported() -> None:
    found = codes(
        public_draft(
            redirect_uris=("http://app.example.org/cb", "https://a.example.org/x#y"),
            scope="patient/Observation.sr",
            client_name="x" * 300,
        )
    )
    assert found == [
        C.REDIRECT_URI_INSECURE,
        C.REDIRECT_URI_FRAGMENT,
        C.FIELD_TOO_LONG,
        C.INVALID_SCOPE,
    ]


def test_valid_public_client_is_normalised() -> None:
    client = validate_client(
        public_draft(
            scope="patient/Observation.r patient/Observation.s openid",
            allowed_audiences=(R4 + "/",),
            metadata={"client_name#de": "Demo", "contacts": ["ops@example.org"], "x": 1},
            launch_uri="https://app.example.org/launch",
        ),
        SETTINGS,
        now=NOW,
    )
    assert client.token_endpoint_auth_method is TokenEndpointAuthMethod.NONE
    assert client.grant_types == {GrantType.AUTHORIZATION_CODE}
    assert client.allowed_scopes == parse_scopes("openid patient/Observation.rs")
    assert client.allowed_audiences == {R4}
    assert len(client.client_id) == 22
    assert client.status is ClientStatus.ACTIVE
    assert client.created_at == client.updated_at == NOW
    assert client.version == 1
    assert not client.is_backend_service
    # FR-019: allowed scopes feed scope negotiation directly.
    result = negotiate("patient/*.rs openid", allowed=client.allowed_scopes)
    assert result.scope_string == "openid patient/Observation.rs"


def test_valid_backend_and_asymmetric_clients() -> None:
    backend = validate_client(asym(), SETTINGS, now=NOW)
    assert backend.is_backend_service
    assert backend.token_endpoint_auth_method is TokenEndpointAuthMethod.PRIVATE_KEY_JWT
    assert backend.jwks is not None
    by_url = validate_client(
        asym(
            jwks=None,
            jwks_uri="https://keys.example.org/jwks",
            token_endpoint_auth_signing_alg="ES384",
        ),
        SETTINGS,
        now=NOW,
    )
    assert by_url.jwks_uri == "https://keys.example.org/jwks"
    lax = registry_settings(allow_non_system_scopes_for_backend=True)
    assert validate_client(asym(scope="patient/*.rs"), lax, now=NOW).allowed_scopes


def test_r5_only_type_needs_an_r5_audience() -> None:
    draft = public_draft(scope="patient/ActorDefinition.r")
    assert validate_client(draft, SETTINGS, now=NOW).allowed_scopes  # R5 endpoint present
    assert C.INVALID_SCOPE in codes(
        public_draft(scope="patient/ActorDefinition.r", allowed_audiences=(R4,))
    )
    only_r5 = validate_client(
        public_draft(scope="patient/ActorDefinition.r", allowed_audiences=(R5,)), SETTINGS, now=NOW
    )
    assert only_r5.allowed_audiences == {R5}


def test_client_secret_post_needs_advertising() -> None:
    settings = registry_settings(extra_auth_methods=("client_secret_post",))
    client = validate_client(
        public_draft(
            client_type=ClientType.CONFIDENTIAL_SYMMETRIC,
            token_endpoint_auth_method=TokenEndpointAuthMethod.CLIENT_SECRET_POST,
        ),
        settings,
        now=NOW,
    )
    assert client.token_endpoint_auth_method is TokenEndpointAuthMethod.CLIENT_SECRET_POST
