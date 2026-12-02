from __future__ import annotations

import anyio
import pytest

from fracm.config import JwksFetchSettings
from fracm.jose import InMemoryKeySetCache, JwksFetcher, KeysUnavailable
from tests.support.clients import FakeClock
from tests.support.jwks_host import JwksHost
from tests.support.keys import public_jwks, rsa_key

pytestmark = pytest.mark.anyio
URL = "https://keys.example.org/jwks.json"


def fetcher(host: JwksHost, clock: FakeClock, **settings: object) -> JwksFetcher:
    return JwksFetcher(
        JwksFetchSettings.model_validate(settings),
        transport=host.transport(),
        clock=clock,
        cache=InMemoryKeySetCache(),
    )


async def test_cache_respects_max_age() -> None:
    clock = FakeClock()
    host = JwksHost(public_jwks(rsa_key("k1")))
    f = fetcher(host, clock)
    first = await f.get(URL)
    await f.get(URL)
    assert host.calls == 1
    assert [k.kid for k in first.keys] == ["k1"]
    clock.advance(seconds=601)
    await f.get(URL)
    assert host.calls == 2
    await f.aclose()


async def test_no_store_and_default_ttl() -> None:
    clock = FakeClock()
    host = JwksHost(public_jwks(rsa_key("k1")), headers={"Cache-Control": "no-store"})
    f = fetcher(host, clock)
    await f.get(URL)
    await f.get(URL)
    assert host.calls == 2
    host.headers = {}
    await f.get(URL)
    clock.advance(seconds=299)
    await f.get(URL)
    assert host.calls == 3


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"status": 302}, "HTTP 302"),
        ({"status": 500}, "HTTP 500"),
        ({"content_type": "text/html"}, "content type"),
        ({"body": b"x" * 70_000}, "larger than"),
        ({"body": b"not json"}, "invalid"),
        ({"body": b'{"keys": [{"kty": "oct", "kid": "a", "k": "AA"}]}'}, "invalid"),
        ({"fail": True}, "ConnectTimeout"),
    ],
)
async def test_failures(change: dict[str, object], reason: str) -> None:
    host = JwksHost(public_jwks(rsa_key("k1")))
    for name, value in change.items():
        setattr(host, name, value)
    with pytest.raises(KeysUnavailable, match=reason):
        await fetcher(host, FakeClock()).get(URL)


async def test_https_required_unless_private_allowed() -> None:
    host = JwksHost(public_jwks(rsa_key("k1")))
    with pytest.raises(KeysUnavailable, match="https"):
        await fetcher(host, FakeClock()).get("http://keys.example.org/jwks")
    lax = fetcher(host, FakeClock(), allow_private_networks=True)
    assert await lax.get("http://localhost:8080/jwks")


async def test_expired_entries_are_not_served_on_failure() -> None:
    clock = FakeClock()
    host = JwksHost(public_jwks(rsa_key("k1")))
    f = fetcher(host, clock)
    await f.get(URL)
    clock.advance(seconds=601)
    host.fail = True
    with pytest.raises(KeysUnavailable):
        await f.get(URL)


async def test_refetch_for_unknown_kid_is_throttled() -> None:
    clock = FakeClock()
    host = JwksHost(public_jwks(rsa_key("k1")))
    f = fetcher(host, clock)
    await f.get(URL)
    assert len((await f.get(URL, refresh_for_kid="k1")).keys) == 1
    assert host.calls == 1
    host.jwks = public_jwks(rsa_key("k1"), rsa_key("k2"))
    rotated = await f.get(URL, refresh_for_kid="k2")
    assert host.calls == 2
    assert {k.kid for k in rotated.keys} == {"k1", "k2"}
    await f.get(URL, refresh_for_kid="k3")  # within the throttle window: no refetch
    assert host.calls == 2
    clock.advance(seconds=61)
    await f.get(URL, refresh_for_kid="k3")
    assert host.calls == 3


async def test_single_flight() -> None:
    host = JwksHost(public_jwks(rsa_key("k1")), delay=0.05)
    f = fetcher(host, FakeClock())
    results: list[int] = []

    async def get() -> None:
        results.append(len((await f.get(URL)).keys))

    async with anyio.create_task_group() as group:
        for _ in range(10):
            group.start_soon(get)
    assert host.calls == 1
    assert results == [1] * 10


async def test_single_flight_shares_failures() -> None:
    host = JwksHost(public_jwks(rsa_key("k1")), delay=0.05, status=500)
    f = fetcher(host, FakeClock())
    errors: list[str] = []

    async def get() -> None:
        try:
            await f.get(URL)
        except KeysUnavailable as exc:
            errors.append(str(exc))

    async with anyio.create_task_group() as group:
        for _ in range(3):
            group.start_soon(get)
    assert host.calls == 1
    assert len(errors) == 3


async def test_default_construction() -> None:
    f = JwksFetcher()
    assert f.settings.max_bytes == 65536
    assert f.clock.now().tzinfo is not None
    await f.aclose()
