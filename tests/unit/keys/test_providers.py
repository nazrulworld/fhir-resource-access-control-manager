from __future__ import annotations

import base64
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, cast

import anyio.to_thread
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from joserfc import jwt
from joserfc.jwk import KeySet, RSAKey
from pydantic import SecretStr

from fracm.config import KeySettings, TokenSettings
from fracm.keys import (
    DatabaseKeyProvider,
    KeyProviderError,
    StaticKeyProvider,
    database,
    unwrap_private_key,
)
from fracm.storage import InMemorySessionProvider

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

pytestmark = pytest.mark.anyio
NOW = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)
M1 = SecretStr(base64.b64encode(b"1" * 32).decode())
M2 = SecretStr(base64.b64encode(b"2" * 32).decode())
PRIVATE_MEMBERS = {"d", "p", "q", "dp", "dq", "qi"}


class Clock:
    def __init__(self) -> None:
        self.current = NOW

    def now(self) -> datetime:
        return self.current


@pytest.fixture(autouse=True)
def fast_keys(monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest) -> None:
    """Generate 2048-bit keys, except in the test that checks the real size."""
    if request.node.name.startswith("test_real_keys"):
        return
    real: Callable[[int], tuple[RSAKey, bytes]] = database.generate_rsa_key

    def fast(bits: int) -> tuple[RSAKey, bytes]:
        assert bits == 3072
        return real(2048)

    monkeypatch.setattr(database, "generate_rsa_key", fast)


def settings(**overrides: Any) -> KeySettings:
    data: dict[str, Any] = {"master_keys": {"m1": M1}, "active_master_key_id": "m1"}
    data.update(overrides)
    return KeySettings(**data)


def provider(
    sessions: InMemorySessionProvider, clock: Clock, **overrides: Any
) -> DatabaseKeyProvider:
    return DatabaseKeyProvider(
        settings=settings(**overrides),
        sessions=sessions,
        clock=clock,
        tokens=TokenSettings(access_token_lifetime=3600),
    )


def statuses(sessions: InMemorySessionProvider) -> list[str]:
    return [
        k.status for k in sorted(sessions.store.signing_keys.values(), key=lambda k: k.created_at)
    ]


async def test_ensure_current_creates_active_and_next() -> None:
    sessions, clock = InMemorySessionProvider(), Clock()
    keys = provider(sessions, clock)
    await keys.ensure_current()
    assert sorted(statuses(sessions)) == ["active", "next"]
    published = await keys.public_keys()
    assert len(published) == 2
    for jwk in published:
        assert set(jwk) == {"kty", "n", "e", "kid", "use", "alg"}
        assert jwk["use"] == "sig"
        assert jwk["alg"] == "RS256"
    for stored in sessions.store.signing_keys.values():
        assert b"PRIVATE" not in stored.encrypted_private_key
        assert not PRIVATE_MEMBERS & set(stored.public_jwk)
    # Idempotent.
    await keys.ensure_current()
    assert len(sessions.store.signing_keys) == 2


async def test_signing_key_signs_rs256_verifiable_by_jwks() -> None:
    keys = provider(InMemorySessionProvider(), Clock())
    await keys.ensure_current()
    signing = await keys.signing_key()
    token = await signing.sign({"typ": "at+jwt", "alg": "none"}, {"sub": "u"})
    key_set = KeySet.import_key_set(cast("Any", {"keys": list(await keys.public_keys())}))
    decoded = jwt.decode(token, key_set, algorithms=["RS256"])
    assert decoded.header == {"typ": "at+jwt", "alg": "RS256", "kid": signing.kid}
    assert decoded.claims == {"sub": "u"}
    assert "key" not in repr(signing).split("kid")[0]


@pytest.mark.smart("OIDC-06")
async def test_rotation_and_retirement() -> None:
    sessions, clock = InMemorySessionProvider(), Clock()
    keys = provider(sessions, clock)
    await keys.ensure_current()
    first = (await keys.signing_key()).kid
    next_kid = next(k.kid for k in sessions.store.signing_keys.values() if k.status == "next")
    await keys.rotate()
    assert (await keys.signing_key()).kid == next_kid
    by_kid = sessions.store.signing_keys
    assert by_kid[first].status == "retiring"
    assert by_kid[first].retire_after == NOW + timedelta(seconds=3600, minutes=5)
    assert len(await keys.public_keys()) == 3
    # Still published before retire_after.
    clock.current = NOW + timedelta(minutes=64)
    await keys.ensure_current()
    assert by_kid[first].status == "retiring"
    clock.current = NOW + timedelta(minutes=66)
    await keys.ensure_current()
    assert sessions.store.signing_keys[first].status == "retired"
    assert first not in {str(k["kid"]) for k in await keys.public_keys()}


async def test_automatic_rotation_after_interval() -> None:
    sessions, clock = InMemorySessionProvider(), Clock()
    keys = provider(sessions, clock, rotation_interval=7200)
    await keys.ensure_current()
    first = (await keys.signing_key()).kid
    clock.current = NOW + timedelta(hours=1)
    await keys.ensure_current()
    assert (await keys.signing_key()).kid == first
    clock.current = NOW + timedelta(hours=2)
    await keys.ensure_current()
    assert (await keys.signing_key()).kid != first
    assert sessions.store.signing_keys[first].status == "retiring"


async def test_rotate_without_next_generates_active() -> None:
    sessions, clock = InMemorySessionProvider(), Clock()
    keys = provider(sessions, clock)
    await keys.rotate()
    assert sorted(statuses(sessions)) == ["active", "next"]
    await keys.rotate()
    await keys.rotate()
    assert sorted(statuses(sessions)) == ["active", "next", "retiring", "retiring"]
    for kid, key in list(sessions.store.signing_keys.items()):
        if key.status == "retiring":
            del sessions.store.signing_keys[kid]
    for kid, key in list(sessions.store.signing_keys.items()):
        if key.status == "next":
            del sessions.store.signing_keys[kid]
    await keys.ensure_current()
    assert sorted(statuses(sessions)) == ["active", "next"]


async def test_other_instances_see_rotation_after_refresh_interval() -> None:
    sessions, clock = InMemorySessionProvider(), Clock()
    one, two = provider(sessions, clock), provider(sessions, clock)
    await one.ensure_current()
    before = (await two.signing_key()).kid
    await one.rotate()
    assert (await two.signing_key()).kid == before
    clock.current = NOW + timedelta(seconds=61)
    assert (await two.signing_key()).kid == (await one.signing_key()).kid


async def test_fails_closed_on_wrong_or_missing_master_key() -> None:
    sessions, clock = InMemorySessionProvider(), Clock()
    await provider(sessions, clock).ensure_current()
    wrong = SecretStr(base64.b64encode(b"9" * 32).decode())
    with pytest.raises(KeyProviderError, match="cannot decrypt"):
        await provider(sessions, clock, master_keys={"m1": wrong}).ensure_current()
    with pytest.raises(KeyProviderError, match="not configured"):
        await provider(
            sessions, clock, master_keys={"m2": M2}, active_master_key_id="m2"
        ).ensure_current()


async def test_signing_key_without_keys_fails() -> None:
    keys = provider(InMemorySessionProvider(), Clock())
    with pytest.raises(KeyProviderError, match="ensure_current"):
        await keys.signing_key()


async def test_corrupt_stored_key_type_fails_closed() -> None:
    sessions, clock = InMemorySessionProvider(), Clock()
    await provider(sessions, clock).ensure_current()
    ec_der = (
        __import__("cryptography.hazmat.primitives.asymmetric.ec", fromlist=["ec"])
        .generate_private_key(
            __import__("cryptography.hazmat.primitives.asymmetric.ec", fromlist=["ec"]).SECP256R1()
        )
        .private_bytes(
            serialization.Encoding.DER,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    from fracm.keys import wrap_private_key  # noqa: PLC0415

    for kid, key in list(sessions.store.signing_keys.items()):
        nonce, ciphertext = wrap_private_key(
            ec_der, master_key=b"1" * 32, kid=kid, master_key_id="m1"
        )
        sessions.store.signing_keys[kid] = replace(
            key, nonce=nonce, encrypted_private_key=ciphertext
        )
    with pytest.raises(KeyProviderError, match="not an RSA key"):
        await provider(sessions, clock).ensure_current()


async def test_rewrap_moves_to_new_master_key() -> None:
    sessions, clock = InMemorySessionProvider(), Clock()
    await provider(sessions, clock).ensure_current()
    await provider(sessions, clock).rotate()
    retired = next(iter(sessions.store.signing_keys.values()))
    sessions.store.signing_keys[retired.kid] = replace(retired, status="retired")
    both = provider(sessions, clock, master_keys={"m1": M1, "m2": M2}, active_master_key_id="m2")
    assert await both.rewrap() == 2
    assert await both.rewrap() == 0
    only_new = provider(sessions, clock, master_keys={"m2": M2}, active_master_key_id="m2")
    await only_new.ensure_current()
    assert len(await only_new.public_keys()) == 2


async def test_real_keys_are_rsa_3072_and_generated_in_a_thread(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []
    real_run_sync = anyio.to_thread.run_sync

    async def recording(func: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        calls.append(getattr(func, "__name__", "lambda"))
        return await real_run_sync(func, *args, **kwargs)

    monkeypatch.setattr(anyio.to_thread, "run_sync", recording)
    sessions, clock = InMemorySessionProvider(), Clock()
    keys = provider(sessions, clock)
    await keys.ensure_current()
    signing = await keys.signing_key()
    await signing.sign({}, {"sub": "u"})
    stored = sessions.store.signing_keys[signing.kid]
    der = unwrap_private_key(
        stored.encrypted_private_key,
        stored.nonce,
        master_key=b"1" * 32,
        kid=stored.kid,
        master_key_id="m1",
    )
    private = serialization.load_der_private_key(der, password=None)
    assert isinstance(private, rsa.RSAPrivateKey)
    assert private.key_size == 3072
    assert calls.count("generate_rsa_key") == 2
    assert "<lambda>" in calls  # signing


def _pem(bits: int) -> bytes:
    return rsa.generate_private_key(public_exponent=65537, key_size=bits).private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )


async def test_static_provider() -> None:
    pem = _pem(2048)
    keys = StaticKeyProvider(pem)
    signing = await keys.signing_key()
    published: Sequence[dict[str, Any]] = await keys.public_keys()
    assert published[0]["kid"] == signing.kid
    assert not PRIVATE_MEMBERS & set(published[0])
    jwk = dict(RSAKey.import_key(pem).as_dict(private=True))
    from_jwk = StaticKeyProvider(jwk, kid="mine")
    assert (await from_jwk.signing_key()).kid == "mine"
    assert (await from_jwk.public_keys())[0]["kid"] == "mine"


@pytest.mark.parametrize(
    ("source", "match"),
    [
        ("not a key", "needs a private RSA key"),
        ({"kty": "RSA", "n": "AQAB"}, "needs a private RSA key"),
    ],
)
def test_static_provider_rejects_bad_input(source: Any, match: str) -> None:
    with pytest.raises(KeyProviderError, match=match):
        StaticKeyProvider(source)


def test_static_provider_rejects_public_and_small_keys() -> None:
    public = dict(RSAKey.import_key(_pem(2048)).as_dict(private=False))
    with pytest.raises(KeyProviderError, match="needs a private key"):
        StaticKeyProvider(public)
    with pytest.raises(KeyProviderError, match="at least 2048"):
        StaticKeyProvider(_pem(1024))
