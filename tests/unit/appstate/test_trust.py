"""Effective App State trust and the origin default (feature 006 FR-012, research R5)."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime

import pytest

from fracm.appstate import StateCode, StateCodeTrust, TrustContext
from fracm.appstate.trust import effective_trust, verified_origin
from fracm.clients import Client, ClientStatus, RegistrationOrigin
from fracm.oauth import ClientType, GrantType, TokenEndpointAuthMethod
from fracm.scopes import parse_scopes

NOW = datetime(2026, 12, 3, tzinfo=UTC)
P, U, G = TrustContext.PATIENT, TrustContext.USER, TrustContext.GLOBAL


def app(*redirects: str, jwks_uri: str | None = None) -> Client:
    return Client(
        client_id="app",
        client_type=ClientType.PUBLIC,
        token_endpoint_auth_method=TokenEndpointAuthMethod.NONE,
        grant_types=frozenset({GrantType.AUTHORIZATION_CODE}),
        redirect_uris=redirects,
        launch_uri=None,
        allowed_scopes=parse_scopes("patient/Basic.cruds"),
        allowed_audiences=frozenset(),
        jwks_uri=jwks_uri,
        jwks=None,
        token_endpoint_auth_signing_alg=None,
        client_name=None,
        metadata={},
        status=ClientStatus.ACTIVE,
        origin=RegistrationOrigin.ADMINISTRATIVE,
        created_at=NOW,
        updated_at=NOW,
        version=1,
    )


@pytest.mark.parametrize(
    ("client", "origin"),
    [
        (app("https://a.example.org/cb"), "https://a.example.org"),
        (
            app("https://a.example.org/cb", "https://A.example.org:443/other"),
            "https://a.example.org",
        ),
        (app("https://a.example.org/cb", "https://a.example.org:8443/cb"), None),
        (app("https://a.example.org/cb", "https://b.example.org/cb"), None),
        (app("com.example.app:/cb"), None),
        (app(), None),
        (app(jwks_uri="https://svc.example.org/jwks.json"), "https://svc.example.org"),
        (
            app("https://a.example.org/cb", jwks_uri="https://svc.example.org/jwks"),
            "https://a.example.org",
        ),
    ],
)
def test_verified_origin(client: Client, origin: str | None) -> None:
    assert verified_origin(client) == origin


def test_origin_default_covers_patient_and_user_but_never_global() -> None:
    [trust] = effective_trust(app("https://a.example.org/cb"))
    assert trust == StateCodeTrust(None, "https://a.example.org", None, frozenset({P, U}))
    code = StateCode("https://a.example.org/state", "keys")
    assert trust.matches(code, P)
    assert trust.matches(code, U)
    assert not trust.matches(code, G)
    assert not trust.matches(StateCode("https://a.example.org.evil.com", "keys"), P)


def test_no_single_origin_means_no_default_trust() -> None:
    assert effective_trust(app("https://a.example.org/cb", "https://b.example.org/cb")) == ()
    assert effective_trust(app()) == ()


def test_explicit_trust_replaces_the_default() -> None:
    explicit = (StateCodeTrust("https://a.example.org", None, "hospital-config", frozenset({G})),)
    client = replace(app("https://b.example.org/cb"), app_state_trust=explicit)
    assert effective_trust(client) == explicit


def test_ipv6_loopback_redirect_gets_the_origin_default() -> None:
    [trust] = effective_trust(app("http://[::1]:8080/cb"))
    assert trust.system_origin == "http://[::1]:8080"
    assert trust.matches(StateCode("http://[::1]:8080/state", "k"), P)
