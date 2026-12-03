"""``private_key_jwt`` (RFC 7523; client-confidential-asymmetric.html), research R11."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pytest
from joserfc import jwt

from fracm.authz import InvalidClient
from fracm.clients import ClientService, ClientStatus, ClientType, InMemorySessionProvider
from fracm.config import JwksFetchSettings
from fracm.jose import InMemoryKeySetCache, JwksFetcher
from fracm.jose.resolver import ClientKeyResolver
from fracm.token_endpoint import JWT_BEARER, ClientAuthenticator, PrivateKeyJwtVerifier
from tests.support.assertions import TOKEN_URL, assertion
from tests.support.clients import FakeClock, make_service, public_draft, registry_settings
from tests.support.jwks_host import JwksHost
from tests.support.keys import ec_key, public_jwks, rsa_key

pytestmark = pytest.mark.anyio
URL = "https://keys.example.org/jwks.json"


@dataclass
class Setup:
    auth: ClientAuthenticator
    clients: ClientService
    clock: FakeClock
    sessions: InMemorySessionProvider

    @property
    def now(self) -> float:
        return self.clock.now().timestamp()

    async def authenticate(self, token: str, **form: str) -> str:
        data = {"client_assertion_type": JWT_BEARER, "client_assertion": token, **form}
        return (await self.auth.authenticate(data)).client_id


@pytest.fixture
async def s() -> Setup:
    clock = FakeClock()
    sessions = InMemorySessionProvider()
    clients = make_service(sessions=sessions, clock=clock)
    cases: list[tuple[str, dict[str, Any]]] = [
        ("inline", {"jwks": public_jwks(rsa_key("r1"), ec_key("e1"))}),
        ("by-url", {"jwks_uri": URL}),
        (
            "pinned",
            {"jwks": public_jwks(rsa_key("r1")), "token_endpoint_auth_signing_alg": "RS384"},
        ),
        ("off", {"jwks": public_jwks(rsa_key("r1"))}),
    ]
    for client_id, extra in cases:
        await clients.create(
            public_draft(
                client_id=client_id, client_type=ClientType.CONFIDENTIAL_ASYMMETRIC, **extra
            ),
            actor=None,
        )
    await clients.set_status("off", ClientStatus.DISABLED, actor=None)
    await clients.create(public_draft(client_id="public"), actor=None)
    fetcher = JwksFetcher(
        JwksFetchSettings(),
        transport=JwksHost(public_jwks(ec_key("e9"))).transport(),
        clock=clock,
        cache=InMemoryKeySetCache(),
    )
    verifier = PrivateKeyJwtVerifier(
        settings=registry_settings(),
        clients=clients,
        resolver=ClientKeyResolver(clients, fetcher),
        sessions=sessions,
        clock=clock,
    )
    return Setup(
        ClientAuthenticator(clients=clients, assertions=verifier), clients, clock, sessions
    )


@pytest.mark.smart("SMART-ASYM-07")
@pytest.mark.smart("RFC7523-01")
async def test_success_rs384_es384_jwks_uri_and_aud_list(s: Setup) -> None:
    assert await s.authenticate(assertion(rsa_key("r1"), "inline", now=s.now)) == "inline"
    assert await s.authenticate(assertion(ec_key("e1"), "inline", now=s.now)) == "inline"
    assert await s.authenticate(assertion(ec_key("e9"), "by-url", now=s.now)) == "by-url"
    listed = assertion(rsa_key("r1"), "inline", now=s.now, aud=["https://x.org", TOKEN_URL])
    assert await s.authenticate(listed, client_id="inline") == "inline"
    jku = assertion(ec_key("e9"), "by-url", now=s.now, header={"jku": URL})
    assert await s.authenticate(jku) == "by-url"
    assert await s.authenticate(assertion(rsa_key("r1"), "pinned", now=s.now)) == "pinned"


def _cases(now: float) -> dict[str, Any]:
    r1 = rsa_key("r1")
    return {
        "typ": lambda: assertion(r1, "inline", now=now, header={"typ": "at+jwt"}),
        "no kid": lambda: assertion(r1, "inline", now=now, header={"kid": None}),
        "alg RS256": lambda: assertion(r1, "inline", alg="RS256", now=now),
        "alg none": lambda: _unsigned("inline", now),
        "iss != sub": lambda: assertion(r1, "inline", now=now, sub="other"),
        "no iss": lambda: assertion(r1, "inline", now=now, iss=None, sub=None),
        "unknown client": lambda: assertion(r1, "nobody", now=now),
        "disabled client": lambda: assertion(r1, "off", now=now),
        "public client": lambda: assertion(r1, "public", now=now),
        "pinned alg": lambda: assertion(ec_key("e1"), "pinned", now=now),
        "jku mismatch": lambda: assertion(
            ec_key("e9"), "by-url", now=now, header={"jku": "https://evil.example.org/k"}
        ),
        "unknown kid": lambda: assertion(rsa_key("zz"), "inline", now=now),
        "bad signature": lambda: _resigned(now),
        "aud": lambda: assertion(r1, "inline", now=now, aud="https://other.example.org/token"),
        "aud list without us": lambda: assertion(r1, "inline", now=now, aud=["https://x.org"]),
        "expired": lambda: assertion(r1, "inline", now=now, exp=int(now) - 1),
        "no exp": lambda: assertion(r1, "inline", now=now, exp=None),
        "exp not a number": lambda: assertion(r1, "inline", now=now, exp="soon"),
        "exp too far": lambda: assertion(r1, "inline", now=now, exp=int(now) + 301),
        "iat in future": lambda: assertion(r1, "inline", now=now, iat=int(now) + 61),
        "nbf in future": lambda: assertion(r1, "inline", now=now, nbf=int(now) + 61),
        "no jti": lambda: assertion(r1, "inline", now=now, jti=None),
        "long jti": lambda: assertion(r1, "inline", now=now, jti="j" * 256),
        "garbage": lambda: "not.a.jwt",
        "payload not an object": lambda: _array_payload(now),
    }


def _unsigned(client_id: str, now: float) -> str:
    import base64  # noqa: PLC0415
    import json  # noqa: PLC0415

    def part(data: object) -> str:
        return base64.urlsafe_b64encode(json.dumps(data).encode()).rstrip(b"=").decode()

    claims = {"iss": client_id, "sub": client_id, "aud": TOKEN_URL, "exp": int(now) + 60}
    return f"{part({'alg': 'none', 'kid': 'r1', 'typ': 'JWT'})}.{part(claims)}."


def _resigned(now: float) -> str:
    good = assertion(rsa_key("r1"), "inline", now=now)
    other = assertion(rsa_key("other", 2048), "inline", now=now, header={"kid": "r1"})
    return ".".join([*good.split(".")[:2], other.split(".")[2]])


def _array_payload(now: float) -> str:
    del now
    header = {"alg": "RS384", "kid": "r1", "typ": "JWT"}
    token = jwt.encode(header, {}, rsa_key("r1"), algorithms=["RS384"])
    head, _, signature = token.split(".")
    return f"{head}.WzFd.{signature}"  # base64url of [1]


@pytest.mark.smart("SMART-ASYM-06")
@pytest.mark.smart("RFC7523-02")
@pytest.mark.parametrize("case", sorted(_cases(0)))
async def test_rejections_are_invalid_client(s: Setup, case: str) -> None:
    token = _cases(s.now)[case]()
    with pytest.raises(InvalidClient) as info:
        await s.authenticate(token)
    assert info.value.status == 401


async def test_wrong_assertion_type(s: Setup) -> None:
    token = assertion(rsa_key("r1"), "inline", now=s.now)
    with pytest.raises(InvalidClient, match="client_assertion_type"):
        await s.auth.authenticate({"client_assertion_type": "urn:other", "client_assertion": token})


@pytest.mark.smart("RFC7523-03")
async def test_jti_replay_and_reuse_after_expiry(s: Setup) -> None:
    token = assertion(rsa_key("r1"), "inline", now=s.now, jti="once")
    assert await s.authenticate(token) == "inline"
    with pytest.raises(InvalidClient, match="already used"):
        await s.authenticate(token)
    other_client = assertion(ec_key("e9"), "by-url", now=s.now, jti="once")
    assert await s.authenticate(other_client) == "by-url"
    s.clock.advance(seconds=300)
    async with s.sessions() as uow:
        assert await uow.assertion_jtis.purge_expired(s.clock.now()) == 2
    fresh = assertion(rsa_key("r1"), "inline", now=s.now, jti="once")
    assert await s.authenticate(fresh) == "inline"
