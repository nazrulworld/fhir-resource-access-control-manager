"""Token validation strategies of the guard (FR-001 to FR-006; research R4)."""

from __future__ import annotations

import json
from datetime import timedelta
from typing import TYPE_CHECKING

import httpx
import pytest
from joserfc import jws, jwt
from pydantic import SecretStr

from fracm.clients import ClientStatus
from fracm.config import ConfigurationError, JwksFetchSettings
from fracm.guard.validation import (
    AuthorizationServerUnavailable,
    InProcessValidator,
    IntrospectionValidator,
    LocalJwtValidator,
    TokenRejected,
)
from fracm.jose import JwksFetcher
from fracm.tokens import mint_access_token
from tests.support.authz import KEYS
from tests.support.clients import AUTH, R4, R5, FakeClock
from tests.support.guard import TokenFactory, guard_settings, token_factory
from tests.support.jwks_host import JwksHost
from tests.support.keys import public_jwks, rsa_key

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from fracm.guard.validation import TokenValidator, ValidatedToken

pytestmark = pytest.mark.anyio
INTROSPECT = f"{AUTH}/introspect"
JWKS = f"{AUTH}/jwks"


async def rejected(validator: TokenValidator, token: str, audience: str = R4) -> TokenRejected:
    with pytest.raises(TokenRejected) as caught:
        await validator.validate(token, audience=audience)
    assert token not in str(caught.value)
    return caught.value


# --- in-process ------------------------------------------------------------------------------


async def test_in_process_valid_token() -> None:
    f = await token_factory()
    validator = InProcessValidator(f.inspector, clock=f.clock)
    token = await f.user(
        "launch/patient patient/Observation.rs fhirUser openid",
        patient="p1",
        encounter="e1",
        fhir_user="Practitioner/1",
        fhir_context=({"reference": "Appointment/9"},),
    )
    found = await validator.validate(token, audience=R4)
    assert (found.client_id, found.subject, found.audience) == ("app", "alice", R4)
    assert found.launch.patient == "p1"
    assert found.launch.encounter == "e1"
    assert found.launch.fhir_context[0].reference == "Appointment/9"
    assert found.fhir_user == "Practitioner/1"
    assert found.expires_at == f.clock.now() + timedelta(hours=1)
    plain = await validator.validate(
        await f.user("patient/Observation.rs", patient="p1", fhir_user="Practitioner/1"),
        audience=R4,
    )
    assert plain.fhir_user is None


async def test_in_process_rejections() -> None:
    f = await token_factory()
    validator = InProcessValidator(f.inspector)
    token = await f.user("patient/Observation.rs", patient="p1")
    await rejected(validator, token, R5)
    await rejected(validator, "unknown-opaque-value")
    await rejected(validator, "a.b.c")
    revoked = await f.user("patient/Observation.rs", patient="p1")
    jti = json.loads(jws.extract_compact(revoked.encode()).payload)["jti"]
    assert await f.tokens.revoke_access_token(jti)
    await rejected(validator, revoked)
    await f.clients.set_status("app", ClientStatus.DISABLED, actor=None)
    await rejected(validator, token)
    await f.clients.set_status("app", ClientStatus.ACTIVE, actor=None)
    assert (await validator.validate(token, audience=R4)).client_id == "app"
    f.clock.advance(hours=2)
    await rejected(validator, token)


async def test_in_process_refresh_tokens_are_not_access_tokens() -> None:
    f = await token_factory()
    validator = InProcessValidator(f.inspector)
    await rejected(validator, await _refresh_token(f))


async def _refresh_token(f: TokenFactory) -> str:
    from uuid import uuid4  # noqa: PLC0415

    from fracm.context import LaunchContext  # noqa: PLC0415
    from fracm.scopes import parse_scopes  # noqa: PLC0415
    from fracm.tokens import GrantContext, RedeemedCode  # noqa: PLC0415

    client = await f.clients.get("app")
    code = RedeemedCode(
        code_id=uuid4(),
        client_id="app",
        user_id="alice",
        session_id=uuid4(),
        aud=R4,
        scopes=parse_scopes("patient/Observation.rs offline_access"),
        context=GrantContext(LaunchContext(patient="p1")),
        auth_time=f.clock.now(),
    )
    issued = await f.tokens.issue_for_code(code, client=client)
    assert issued.refresh_token is not None
    return issued.refresh_token


# --- introspection ---------------------------------------------------------------------------


class AuthServer:
    """A scripted introspection endpoint."""

    def __init__(self, clock: FakeClock) -> None:
        self.clock = clock
        self.calls: list[httpx.Request] = []
        self.answer: Callable[[httpx.Request], Awaitable[httpx.Response]] = self.active

    def body(self, **overrides: object) -> dict[str, object]:
        data: dict[str, object] = {
            "active": True,
            "client_id": "app",
            "scope": "launch/patient patient/Observation.rs fhirUser",
            "sub": "alice",
            "aud": R4,
            "iss": AUTH,
            "exp": int((self.clock.now() + timedelta(minutes=5)).timestamp()),
            "patient": "p1",
            "fhirContext": [{"reference": "Appointment/9"}],
            "fhirUser": "Practitioner/1",
            "token_type": "Bearer",
        }
        data.update(overrides)
        return {k: v for k, v in data.items() if v is not None}

    async def active(self, request: httpx.Request) -> httpx.Response:
        del request
        return httpx.Response(200, json=self.body())

    async def handler(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        return await self.answer(request)

    def respond(self, **body: object) -> None:
        async def answer(request: httpx.Request) -> httpx.Response:
            del request
            return httpx.Response(200, json=self.body(**body))

        self.answer = answer


def introspector(cache: int = 0) -> tuple[IntrospectionValidator, AuthServer, FakeClock]:
    clock = FakeClock()
    server = AuthServer(clock)
    settings = guard_settings(
        validation="introspection",
        introspection_endpoint=INTROSPECT,
        resource_server_credential=SecretStr("frs_test-credential"),
        introspection_cache_seconds=cache,
    )
    validator = IntrospectionValidator(
        settings=settings, transport=httpx.MockTransport(server.handler), clock=clock
    )
    return validator, server, clock


async def test_introspection_valid_token_and_request_shape() -> None:
    validator, server, clock = introspector()
    found = await validator.validate("tk9f3-1", audience=R4)
    assert (found.client_id, found.subject, found.fhir_user) == ("app", "alice", "Practitioner/1")
    assert found.launch.patient == "p1"
    assert found.launch.fhir_context[0].reference == "Appointment/9"
    assert found.expires_at == clock.now().replace(microsecond=0) + timedelta(minutes=5)
    [request] = server.calls
    assert str(request.url) == INTROSPECT
    assert request.headers["authorization"] == "Bearer frs_test-credential"
    assert request.headers["content-type"] == "application/x-www-form-urlencoded"
    assert request.content == b"token=tk9f3-1"
    server.respond(aud=[R5, R4])
    assert (await validator.validate("tk9f3-2", audience=R4)).audience == R4


@pytest.mark.parametrize(
    "body",
    [
        {"active": False},
        {"aud": None},
        {"aud": R5},
        {"aud": [R5]},
        {"exp": 1},
    ],
)
async def test_introspection_rejections(body: dict[str, object]) -> None:
    validator, server, _ = introspector()
    server.respond(**body)
    await rejected(validator, "tk9f3")


@pytest.mark.parametrize(
    "answer",
    ["500", "timeout", "not-json", "list", "no-exp", "no-client", "no-scope", "bad-context"],
)
async def test_introspection_fails_closed(answer: str) -> None:
    validator, server, _ = introspector()

    async def misbehave(request: httpx.Request) -> httpx.Response:
        match answer:
            case "500":
                return httpx.Response(500)
            case "timeout":
                raise httpx.ConnectTimeout("timeout", request=request)
            case "not-json":
                return httpx.Response(200, content=b"<html>")
            case "list":
                return httpx.Response(200, json=[])
            case "no-exp":
                return httpx.Response(200, json=server.body(exp=None))
            case "no-client":
                return httpx.Response(200, json=server.body(client_id=None))
            case "no-scope":
                return httpx.Response(200, json=server.body(scope=None))
            case _:
                empty_item: dict[str, object] = {}
                return httpx.Response(200, json=server.body(fhirContext=[empty_item]))

    server.answer = misbehave
    with pytest.raises(AuthorizationServerUnavailable) as caught:
        await validator.validate("tok-secret", audience=R4)
    assert "tok-secret" not in str(caught.value)


async def test_introspection_cache_rules() -> None:
    validator, server, clock = introspector(cache=0)
    await validator.validate("tk9f3", audience=R4)
    await validator.validate("tk9f3", audience=R4)
    assert len(server.calls) == 2

    validator, server, clock = introspector(cache=30)
    await validator.validate("tk9f3", audience=R4)
    await validator.validate("tk9f3", audience=R4)
    assert len(server.calls) == 1
    await rejected(validator, "tk9f3", R5)
    assert len(server.calls) == 1
    clock.advance(seconds=31)
    await validator.validate("tk9f3", audience=R4)
    assert len(server.calls) == 2

    server.respond(exp=int((clock.now() + timedelta(seconds=10)).timestamp()))
    await validator.validate("short", audience=R4)
    clock.advance(seconds=11)
    server.respond()
    await validator.validate("short", audience=R4)
    assert len(server.calls) == 4

    server.respond(active=False)
    await rejected(validator, "gone")
    await rejected(validator, "gone")
    assert len(server.calls) == 6


async def test_introspection_cache_is_bounded() -> None:
    validator, server, clock = introspector(cache=60)
    validator.max_cache_entries = 2
    for token in ("tk-a", "tk-b", "tk-a"):
        await validator.validate(token, audience=R4)
    assert len(server.calls) == 2
    await validator.validate("tk-c", audience=R4)  # full and nothing expired: cache cleared
    await validator.validate("tk-a", audience=R4)
    assert len(server.calls) == 4
    clock.advance(seconds=61)
    await validator.validate("tk-d", audience=R4)  # full, but both entries expired: purged
    await validator.validate("tk-d", audience=R4)
    assert len(server.calls) == 5


# --- local JWT -------------------------------------------------------------------------------


async def local(leeway: int = 0) -> tuple[LocalJwtValidator, TokenFactory]:
    f = await token_factory()
    settings = guard_settings(validation="local-jwt", leeway_seconds=leeway)
    return LocalJwtValidator(settings=settings, keys=KEYS, clock=f.clock), f


async def test_local_valid_token_has_no_fhir_context() -> None:
    validator, f = await local()
    token = await f.user(
        "launch/patient patient/Observation.rs fhirUser",
        patient="p1",
        encounter="e1",
        fhir_user="Practitioner/1",
        fhir_context=({"reference": "Appointment/9"},),
    )
    found = await validator.validate(token, audience=R4)
    assert (found.client_id, found.subject, found.fhir_user) == ("app", "alice", "Practitioner/1")
    assert (found.launch.patient, found.launch.encounter) == ("p1", "e1")
    assert found.launch.fhir_context == ()
    backend = await validator.validate(await f.backend(), audience=R4)
    assert backend.subject == "svc"


async def test_local_expiry_and_leeway() -> None:
    validator, f = await local(leeway=30)
    token = await f.user("patient/Observation.rs", patient="p1")
    f.clock.advance(seconds=3620)
    assert (await validator.validate(token, audience=R4)).client_id == "app"
    f.clock.advance(seconds=20)
    await rejected(validator, token)
    strict, g = await local()
    late = await g.user("patient/Observation.rs", patient="p1")
    g.clock.advance(seconds=3601)
    await rejected(strict, late)


def _sign(claims: dict[str, object], *, typ: str = "at+jwt", kid: str = "rsa-1") -> str:
    header = {"alg": "RS256", "kid": kid, "typ": typ}
    return jwt.encode(header, claims, rsa_key() if kid == "rsa-1" else rsa_key(kid))


async def test_local_rejections() -> None:
    validator, f = await local()
    token = await f.user("patient/Observation.rs", patient="p1")
    await rejected(validator, token, R5)
    now = int(f.clock.now().timestamp())
    good: dict[str, object] = {
        "iss": AUTH,
        "sub": "alice",
        "aud": R4,
        "client_id": "app",
        "scope": "patient/Observation.rs",
        "exp": now + 60,
        "jti": "j",
    }
    assert (await validator.validate(_sign(good), audience=R4)).client_id == "app"
    for bad in (
        _sign(good, typ="JWT"),
        _sign(good, kid="unknown-kid"),
        _sign({**good, "iss": "https://evil.example.org"}),
        _sign({k: v for k, v in good.items() if k != "scope"}),
        _sign({k: v for k, v in good.items() if k != "client_id"}),
        _sign({k: v for k, v in good.items() if k != "exp"}),
        _sign({**good, "aud": [R5]}),
        "not-a-jwt",
        token[:-4] + "AAAA",
    ):
        await rejected(validator, bad)
    assert (await validator.validate(_sign({**good, "aud": [R5, R4]}), audience=R4)).audience == R4
    other = await mint_access_token(
        KEYS,
        issuer="https://evil.example.org",
        subject="x",
        audience=R4,
        client_id="app",
        scope="patient/Observation.rs",
        issued_at=f.clock.now(),
        lifetime=60,
    )
    await rejected(validator, other.token)


async def test_local_remote_jwks_refetch_and_outage() -> None:
    f = await token_factory()
    host = JwksHost(public_jwks(rsa_key()))
    settings = guard_settings(validation="local-jwt", jwks_uri=JWKS)
    fetcher = JwksFetcher(JwksFetchSettings(), transport=host.transport(), clock=f.clock)
    validator = LocalJwtValidator(settings=settings, fetcher=fetcher, clock=f.clock)
    token = await f.user("patient/Observation.rs", patient="p1")
    assert (await validator.validate(token, audience=R4)).client_id == "app"
    assert host.calls == 1
    claims: dict[str, object] = {
        "iss": AUTH,
        "sub": "a",
        "aud": R4,
        "client_id": "app",
        "scope": "x",
        "exp": 2**40,
    }
    for _ in range(3):
        await rejected(validator, _sign(claims, kid="rotated-away"))
    assert host.calls == 2
    host.fail = True
    cold = LocalJwtValidator(
        settings=settings,
        fetcher=JwksFetcher(JwksFetchSettings(), transport=host.transport(), clock=f.clock),
        clock=f.clock,
    )
    with pytest.raises(AuthorizationServerUnavailable):
        await cold.validate(token, audience=R4)


def test_local_needs_a_key_source() -> None:
    with pytest.raises(ConfigurationError, match="jwks_uri"):
        LocalJwtValidator(settings=guard_settings(validation="local-jwt"))
    assert LocalJwtValidator(settings=guard_settings(validation="local-jwt", jwks_uri=JWKS))


def test_introspection_needs_its_settings() -> None:
    with pytest.raises(ConfigurationError, match="introspection"):
        IntrospectionValidator(settings=guard_settings())


async def test_validated_token_repr_has_no_secrets() -> None:
    validator, server, _ = introspector()
    found: ValidatedToken = await validator.validate("tok-secret-value", audience=R4)
    assert "tok-secret-value" not in repr(found)
    assert server.calls


# --- several audiences (feature 006 research R3) ----------------------------------------------


OTHER = "https://other.example.org/fhir"


async def test_in_process_several_audiences() -> None:
    f = await token_factory()
    validator = InProcessValidator(f.inspector, clock=f.clock)
    token = await f.user("patient/Observation.rs", patient="p1")
    assert (await validator.validate(token, audiences=(OTHER, R4))).audience == R4
    assert (await validator.validate(token, audiences=[R4])).audience == R4
    with pytest.raises(TokenRejected):
        await validator.validate(token, audiences=(OTHER, R5))


async def test_introspection_several_audiences_in_one_call() -> None:
    validator, server, _ = introspector(cache=30)
    assert (await validator.validate("tk9f3-1", audiences=(OTHER, R4))).audience == R4
    assert len(server.calls) == 1
    assert (await validator.validate("tk9f3-1", audience=R4)).audience == R4
    assert len(server.calls) == 1  # cached
    with pytest.raises(TokenRejected):
        await validator.validate("tk9f3-1", audiences=(OTHER, R5))
    assert len(server.calls) == 1  # the cached answer knows every audience of the token
    server.respond(aud=[R5, R4])
    assert (await validator.validate("tk9f3-2", audiences=(R4, R5))).audience == R4


async def test_local_several_audiences() -> None:
    validator, f = await local()
    token = await f.user("patient/Observation.rs", patient="p1")
    assert (await validator.validate(token, audiences=(OTHER, R4))).audience == R4
    with pytest.raises(TokenRejected):
        await validator.validate(token, audiences=(OTHER,))


@pytest.mark.parametrize("kind", ["in-process", "introspection", "local-jwt"])
async def test_exactly_one_of_audience_and_audiences(kind: str) -> None:
    f = await token_factory()
    validators: dict[str, TokenValidator] = {
        "in-process": InProcessValidator(f.inspector, clock=f.clock),
        "introspection": introspector()[0],
        "local-jwt": (await local())[0],
    }
    validator = validators[kind]
    token = await f.user("patient/Observation.rs", patient="p1")
    with pytest.raises(ValueError, match="exactly one"):
        await validator.validate(token)
    with pytest.raises(ValueError, match="exactly one"):
        await validator.validate(token, audience=R4, audiences=(R4,))
