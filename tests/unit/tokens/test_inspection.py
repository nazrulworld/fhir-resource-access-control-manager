"""Token inspection shared by introspection and revocation (research R7; FR-010, FR-011)."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import timedelta
from typing import TYPE_CHECKING
from uuid import uuid4

import pytest
from joserfc import jwt
from joserfc.jwk import KeySet

from fracm.clients import ClientStatus, token_digest, validate_client
from fracm.config import ConfigurationError
from fracm.keys import StaticKeyProvider
from fracm.storage import InMemorySessionProvider
from fracm.storage.records import AccessTokenRecord, RefreshFamily, RefreshTokenRecord
from fracm.tokens import (
    InspectedAccessToken,
    InspectedRefreshToken,
    TokenInspector,
    mint_access_token,
)
from tests.support.clients import AUTH, R4, FakeClock, public_draft, registry_settings
from tests.support.keys import rsa_key
from tests.support.settings_factory import capability_set

if TYPE_CHECKING:
    from collections.abc import Sequence

    from fracm.keys import PublicJwk, SigningKey

pytestmark = pytest.mark.anyio

KEY_A = StaticKeyProvider(dict(rsa_key("insp-a").as_dict(private=True)))
KEY_B = StaticKeyProvider(dict(rsa_key("insp-b").as_dict(private=True)))


@dataclass
class SwitchableKeys:
    """Signs with ``signer`` and publishes whatever ``published`` holds."""

    signer: StaticKeyProvider = KEY_A
    published: list[StaticKeyProvider] = field(default_factory=lambda: [KEY_A])
    calls: int = 0

    async def signing_key(self) -> SigningKey:
        return await self.signer.signing_key()

    async def public_keys(self) -> Sequence[PublicJwk]:
        self.calls += 1
        return [k for p in self.published for k in await p.public_keys()]


@dataclass
class World:
    inspector: TokenInspector
    sessions: InMemorySessionProvider
    clock: FakeClock
    keys: SwitchableKeys


async def _world() -> World:
    clock = FakeClock()
    sessions = InMemorySessionProvider()
    settings = registry_settings()
    async with sessions() as uow:
        for client_id in ("app", "other"):
            draft = public_draft(client_id=client_id)
            await uow.clients.add(validate_client(draft, settings, now=clock.now()), None)
    keys = SwitchableKeys()
    inspector = TokenInspector(settings=settings, keys=keys, sessions=sessions, clock=clock)
    return World(inspector, sessions, clock, keys)


async def _access_token(
    w: World, *, issuer: str = AUTH, store: bool = True, **record: object
) -> str:
    minted = await mint_access_token(
        w.keys,
        issuer=issuer,
        subject="u1",
        audience=R4,
        client_id="app",
        scope="patient/*.rs",
        issued_at=w.clock.now(),
        lifetime=3600,
    )
    if store:
        data: dict[str, object] = {
            "jti": minted.jti,
            "client_id": "app",
            "aud": R4,
            "scopes": "patient/*.rs",
            "issued_at": minted.issued_at,
            "expires_at": minted.expires_at,
            "user_id": "u1",
        }
        data.update(record)
        async with w.sessions() as uow:
            await uow.access_tokens.add(AccessTokenRecord(**data))  # type: ignore[arg-type]
    return minted.token


async def _refresh_token(w: World, value: str = "refresh-value", **family: object) -> None:
    now = w.clock.now()
    data: dict[str, object] = {
        "id": uuid4(),
        "client_id": "app",
        "user_id": "u1",
        "aud": R4,
        "scopes": "patient/*.rs offline_access",
        "kind": "offline",
        "code_id": uuid4(),
        "auth_time": now,
        "created_at": now,
        "absolute_expires_at": now + timedelta(days=2),
    }
    data.update(family)
    record = RefreshFamily(**data)  # type: ignore[arg-type]
    async with w.sessions() as uow:
        await uow.refresh_tokens.create_family(record)
        await uow.refresh_tokens.add_token(
            RefreshTokenRecord(
                token_digest=token_digest(value),
                family_id=record.id,
                issued_at=now,
                idle_expires_at=now + timedelta(days=1),
            )
        )


async def _set_client_status(w: World, status: ClientStatus) -> None:
    async with w.sessions() as uow:
        client = await uow.clients.get("app")
        assert client is not None
        await uow.clients.update(
            replace(client, status=status, version=client.version + 1),
            expected_version=client.version,
        )


def test_requires_issuer() -> None:
    with pytest.raises(ConfigurationError, match="issuer"):
        TokenInspector(
            settings=capability_set("backend-services"),
            keys=KEY_A,
            sessions=InMemorySessionProvider(),
        )


async def test_active_access_token() -> None:
    w = await _world()
    token = await _access_token(w)
    found = await w.inspector.inspect(token)
    assert isinstance(found, InspectedAccessToken)
    assert found.client_active
    assert found.record.client_id == "app"
    assert found.claims["sub"] == "u1"
    assert found.is_active(w.clock.now())


async def test_access_token_activity_rules() -> None:
    w = await _world()
    expired = await _access_token(w, expires_at=w.clock.now())
    revoked = await _access_token(w, revoked_at=w.clock.now())
    for token in (expired, revoked):
        found = await w.inspector.inspect(token)
        assert isinstance(found, InspectedAccessToken)
        assert not found.is_active(w.clock.now())
    live = await _access_token(w)
    w.clock.advance(hours=2)
    found = await w.inspector.inspect(live)
    assert found is not None
    assert not found.is_active(w.clock.now())


async def test_disabled_or_deleted_client_is_inactive_and_revivable() -> None:
    w = await _world()
    token = await _access_token(w)
    await _set_client_status(w, ClientStatus.DISABLED)
    found = await w.inspector.inspect(token)
    assert found is not None
    assert not found.is_active(w.clock.now())
    await _set_client_status(w, ClientStatus.ACTIVE)
    revived = await w.inspector.inspect(token)
    assert revived is not None
    assert revived.is_active(w.clock.now())
    async with w.sessions() as uow:
        await uow.clients.delete("app")
    gone = await w.inspector.inspect(token)
    assert gone is not None
    assert not gone.is_active(w.clock.now())


async def test_tokens_that_are_not_ours_are_not_found() -> None:
    w = await _world()
    foreign_issuer = await _access_token(w, issuer="https://evil.example.org")
    unrecorded = await _access_token(w, store=False)
    tampered = (await _access_token(w))[:-4] + "AAAA"
    w.keys.signer = KEY_B
    unknown_kid = await _access_token(w)
    header = {"alg": "RS256", "kid": "insp-a", "typ": "JWT"}
    id_token = jwt.encode(header, {"iss": AUTH, "jti": "x"}, rsa_key("insp-a"))
    no_jti = jwt.encode({**header, "typ": "at+jwt"}, {"iss": AUTH}, rsa_key("insp-a"))
    no_kid = jwt.encode({"alg": "RS256", "typ": "at+jwt"}, {"iss": AUTH, "jti": "x"}, rsa_key())
    for token in (
        foreign_issuer,
        unrecorded,
        tampered,
        unknown_kid,
        id_token,
        no_jti,
        no_kid,
        "a.b.c",
        "not-a-token",
        "",
        "x" * 9000,
    ):
        assert await w.inspector.inspect(token) is None, token[:30]


async def test_retired_key_makes_tokens_unknown() -> None:
    w = await _world()
    w.keys.published = [KEY_A, KEY_B]
    token = await _access_token(w)
    assert await w.inspector.inspect(token) is not None
    w.keys.published = [KEY_B]
    assert await w.inspector.inspect(token) is None


async def test_key_set_is_rebuilt_only_when_published_kids_change(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    w = await _world()
    token = await _access_token(w)
    imports: list[object] = []
    original = KeySet.import_key_set

    def spy(data: object) -> KeySet:
        imports.append(data)
        return original(data)  # type: ignore[arg-type]

    monkeypatch.setattr(KeySet, "import_key_set", spy)
    first = await w.inspector.inspect(token)
    assert await w.inspector.inspect(token) == first
    assert len(imports) == 1
    w.keys.published = [KEY_A, KEY_B]
    await w.inspector.inspect(token)
    assert len(imports) == 2


async def test_refresh_token_activity_rules() -> None:
    w = await _world()
    await _refresh_token(w, "live")
    found = await w.inspector.inspect("live")
    assert isinstance(found, InspectedRefreshToken)
    assert found.is_active(w.clock.now())
    assert found.expires_at() == w.clock.now() + timedelta(days=1)
    await _refresh_token(w, "short-grant", absolute_expires_at=w.clock.now() + timedelta(hours=1))
    short = await w.inspector.inspect("short-grant")
    assert isinstance(short, InspectedRefreshToken)
    assert short.expires_at() == w.clock.now() + timedelta(hours=1)
    await _refresh_token(w, "revoked", revoked_at=w.clock.now())
    revoked = await w.inspector.inspect("revoked")
    assert revoked is not None
    assert not revoked.is_active(w.clock.now())
    async with w.sessions() as uow:
        await uow.refresh_tokens.rotate_atomic(token_digest("live"), w.clock.now())
    rotated = await w.inspector.inspect("live")
    assert rotated is not None
    assert not rotated.is_active(w.clock.now())
    assert await w.inspector.inspect("unknown") is None


async def test_refresh_token_expiry_and_client() -> None:
    w = await _world()
    await _refresh_token(w, "r1", absolute_expires_at=w.clock.now() + timedelta(hours=2))
    w.clock.advance(hours=3)
    expired_grant = await w.inspector.inspect("r1")
    assert expired_grant is not None
    assert not expired_grant.is_active(w.clock.now())
    await _refresh_token(w, "r2")
    w.clock.advance(days=1, seconds=1)
    idle = await w.inspector.inspect("r2")
    assert idle is not None
    assert not idle.is_active(w.clock.now())
    await _refresh_token(w, "r3")
    await _set_client_status(w, ClientStatus.DISABLED)
    disabled = await w.inspector.inspect("r3")
    assert disabled is not None
    assert not disabled.is_active(w.clock.now())


@pytest.mark.smart("RFC7009-04")
async def test_hint_is_only_a_hint() -> None:
    w = await _world()
    access = await _access_token(w)
    await _refresh_token(w, "refresh-1")
    assert isinstance(await w.inspector.inspect(access, hint="refresh_token"), InspectedAccessToken)
    assert isinstance(
        await w.inspector.inspect("refresh-1", hint="access_token"), InspectedRefreshToken
    )
    assert isinstance(await w.inspector.inspect(access, hint="bogus"), InspectedAccessToken)
