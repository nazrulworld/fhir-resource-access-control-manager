from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from fracm.clients import ClientService, ClientStatus, ClientType, InMemorySessionProvider
from fracm.config import JwksFetchSettings
from fracm.jose import InMemoryKeySetCache, JwksFetcher
from fracm.jose.resolver import ClientKeyResolver, KeyResolutionCode, KeyResolutionError
from tests.support.clients import FakeClock, make_service, public_draft
from tests.support.jwks_host import JwksHost
from tests.support.keys import ec_key, public_jwk, public_jwks, rsa_key

if TYPE_CHECKING:
    from pydantic import JsonValue

pytestmark = pytest.mark.anyio
URL = "https://keys.example.org/jwks.json"


async def setup(host: JwksHost) -> tuple[ClientKeyResolver, ClientService]:
    clock = FakeClock()
    service = make_service(sessions=InMemorySessionProvider(), clock=clock)
    fetcher = JwksFetcher(
        JwksFetchSettings(), transport=host.transport(), clock=clock, cache=InMemoryKeySetCache()
    )
    await service.create(
        public_draft(
            client_id="by-url", client_type=ClientType.CONFIDENTIAL_ASYMMETRIC, jwks_uri=URL
        ),
        actor=None,
    )
    await service.create(
        public_draft(
            client_id="inline",
            client_type=ClientType.CONFIDENTIAL_ASYMMETRIC,
            jwks=public_jwks(rsa_key("r1"), ec_key("e1")),
        ),
        actor=None,
    )
    await service.create(public_draft(client_id="public"), actor=None)
    return ClientKeyResolver(service, fetcher), service


async def code_of(resolver: ClientKeyResolver, client_id: str, **kwargs: str) -> KeyResolutionCode:
    with pytest.raises(KeyResolutionError) as info:
        await resolver.resolve(client_id, **kwargs)
    return info.value.code


async def test_jwks_uri_resolution_and_cache() -> None:
    host = JwksHost(public_jwks(rsa_key("r1")))
    resolver, _ = await setup(host)
    key = await resolver.resolve("by-url", kid="r1", alg="RS384")
    assert key.kid == "r1"
    await resolver.resolve("by-url", kid="r1", alg="RS384", jku=URL)
    assert host.calls == 1  # SC-007: warm cache, no network call


async def test_jku_rules() -> None:
    host = JwksHost(public_jwks(rsa_key("r1")))
    resolver, _ = await setup(host)
    assert (
        await code_of(resolver, "by-url", kid="r1", alg="RS384", jku=URL + "/")
        is KeyResolutionCode.JKU_MISMATCH
    )
    assert (
        await code_of(
            resolver, "by-url", kid="r1", alg="RS384", jku="https://evil.example.org/jwks"
        )
        is KeyResolutionCode.JKU_MISMATCH
    )
    assert host.calls == 0
    assert (
        await code_of(resolver, "inline", kid="r1", alg="RS384", jku=URL)
        is KeyResolutionCode.JKU_NOT_ALLOWED
    )


async def test_inline_keys_and_algorithm_fit() -> None:
    resolver, _ = await setup(JwksHost(public_jwks(rsa_key("r1"))))
    assert (await resolver.resolve("inline", kid="e1", alg="ES384")).kid == "e1"
    assert (
        await code_of(resolver, "inline", kid="e1", alg="RS384") is KeyResolutionCode.KEY_NOT_FOUND
    )
    assert (
        await code_of(resolver, "inline", kid="missing", alg="RS384")
        is KeyResolutionCode.KEY_NOT_FOUND
    )
    assert (
        await code_of(resolver, "public", kid="r1", alg="RS384") is KeyResolutionCode.KEY_NOT_FOUND
    )


async def test_rotation_refetch_and_ambiguity() -> None:
    host = JwksHost(public_jwks(rsa_key("r1")))
    resolver, _ = await setup(host)
    await resolver.resolve("by-url", kid="r1", alg="RS384")
    host.jwks = public_jwks(rsa_key("r1"), rsa_key("r2"))
    assert (await resolver.resolve("by-url", kid="r2", alg="RS384")).kid == "r2"
    assert host.calls == 2
    duplicate: dict[str, JsonValue] = {
        "keys": [public_jwk(rsa_key("r1")), public_jwk(rsa_key("r9"))]
    }
    host.jwks = duplicate
    assert (
        await code_of(resolver, "by-url", kid="zz", alg="RS384") is KeyResolutionCode.KEY_NOT_FOUND
    )


async def test_unavailable_keys_and_clients() -> None:
    host = JwksHost(public_jwks(rsa_key("r1")), status=503)
    resolver, service = await setup(host)
    assert (
        await code_of(resolver, "by-url", kid="r1", alg="RS384")
        is KeyResolutionCode.KEYS_UNAVAILABLE
    )
    assert (
        await code_of(resolver, "nobody", kid="r1", alg="RS384")
        is KeyResolutionCode.CLIENT_UNAVAILABLE
    )
    await service.set_status("inline", ClientStatus.DISABLED, actor=None)
    assert (
        await code_of(resolver, "inline", kid="r1", alg="RS384")
        is KeyResolutionCode.CLIENT_UNAVAILABLE
    )
