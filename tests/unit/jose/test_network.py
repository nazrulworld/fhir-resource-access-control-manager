from __future__ import annotations

import httpcore
import httpx
import pytest

from fracm.jose import SafeNetworkBackend, SafeTransport, UnsafeDestinationError
from fracm.jose.network import Resolver, resolve_with_dns

pytestmark = pytest.mark.anyio


class RecordingBackend(httpcore.AsyncMockBackend):
    def __init__(self, buffer: list[bytes]) -> None:
        super().__init__(buffer)
        self.hosts: list[str] = []

    async def connect_tcp(
        self, host: str, port: int, *args: object, **kwargs: object
    ) -> httpcore.AsyncNetworkStream:
        self.hosts.append(host)
        return await super().connect_tcp(host, port)


def resolver(*addresses: str) -> Resolver:
    async def resolve(host: str, port: int) -> list[str]:
        return list(addresses)

    return resolve


@pytest.mark.parametrize(
    "addresses",
    [
        ("10.0.0.5",),
        ("127.0.0.1",),
        ("169.254.169.254",),
        ("::1",),
        ("fc00::1",),
        ("8.8.8.8", "192.168.1.1"),
        (),
    ],
)
async def test_private_or_empty_resolutions_are_refused(addresses: tuple[str, ...]) -> None:
    backend = SafeNetworkBackend(resolve=resolver(*addresses), inner=RecordingBackend([]))
    with pytest.raises(UnsafeDestinationError):
        await backend.connect_tcp("keys.example.org", 443)


async def test_connects_to_the_validated_ip() -> None:
    inner = RecordingBackend([])
    backend = SafeNetworkBackend(resolve=resolver("8.8.4.4", "8.8.8.8"), inner=inner)
    await backend.connect_tcp("keys.example.org", 443)
    assert inner.hosts == ["8.8.4.4"]
    literal = SafeNetworkBackend(inner=inner)
    await literal.connect_tcp("1.1.1.1", 443)
    assert inner.hosts[-1] == "1.1.1.1"
    with pytest.raises(UnsafeDestinationError):
        await literal.connect_tcp("10.1.1.1", 443)


async def test_private_networks_can_be_allowed() -> None:
    inner = RecordingBackend([])
    backend = SafeNetworkBackend(
        allow_private_networks=True, resolve=resolver("127.0.0.1"), inner=inner
    )
    await backend.connect_tcp("localhost", 8080)
    assert inner.hosts == ["127.0.0.1"]


async def test_resolution_failure_and_unix_sockets() -> None:
    async def failing(host: str, port: int) -> list[str]:
        raise OSError("no such host")

    backend = SafeNetworkBackend(resolve=failing, inner=RecordingBackend([]))
    with pytest.raises(UnsafeDestinationError, match="could not resolve"):
        await backend.connect_tcp("nowhere.invalid", 443)
    with pytest.raises(UnsafeDestinationError):
        await backend.connect_unix_socket("/var/run/docker.sock")
    await backend.sleep(0)


async def test_system_resolver() -> None:
    assert "127.0.0.1" in await resolve_with_dns(
        "localhost", 80
    ) or "::1" in await resolve_with_dns("localhost", 80)


async def test_transport_end_to_end_over_mock_tls() -> None:
    inner = RecordingBackend(
        [
            b"HTTP/1.1 200 OK\r\n",
            b"Content-Type: application/json\r\n",
            b"Content-Length: 11\r\n",
            b"\r\n",
            b'{"keys":[]}',
        ]
    )
    transport = SafeTransport(SafeNetworkBackend(resolve=resolver("8.8.8.8"), inner=inner))
    async with httpx.AsyncClient(transport=transport) as client:
        response = await client.get("https://keys.example.org/jwks.json")
    assert response.json() == {"keys": []}
    assert inner.hosts == ["8.8.8.8"]


async def test_transport_refuses_private_destination() -> None:
    transport = SafeTransport(
        SafeNetworkBackend(resolve=resolver("10.0.0.1"), inner=RecordingBackend([]))
    )
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(UnsafeDestinationError):
            await client.get("https://internal.example.org/jwks.json")


async def test_non_ip_resolution_results_are_refused() -> None:
    backend = SafeNetworkBackend(resolve=resolver("not-an-ip"), inner=RecordingBackend([]))
    with pytest.raises(UnsafeDestinationError):
        await backend.connect_tcp("keys.example.org", 443)


async def test_response_stream_without_aclose() -> None:
    from fracm.jose.network import _ResponseStream  # noqa: PLC0415  # pyright: ignore[reportPrivateUsage]

    class Parts:
        def __init__(self) -> None:
            self.items = [b"a", b"b"]

        def __aiter__(self) -> Parts:
            return self

        async def __anext__(self) -> bytes:
            if not self.items:
                raise StopAsyncIteration
            return self.items.pop(0)

    stream = _ResponseStream(Parts())
    assert [part async for part in stream] == [b"a", b"b"]
    await stream.aclose()
