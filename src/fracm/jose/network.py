"""An SSRF-safe HTTP transport for fetching client JWK Sets (FR-029; research R6).

:class:`SafeNetworkBackend` resolves the hostname itself, refuses the connection unless
**every** resolved address is a public (global) address, and then connects to the validated IP.
TLS server-name indication and certificate verification still use the original hostname,
because httpcore passes the request's host to ``start_tls``. Because the connection uses the
address that was checked, a DNS answer cannot change between the check and the connection
(DNS rebinding).
"""

from __future__ import annotations

import ipaddress
import socket
import ssl
from collections.abc import AsyncIterable, AsyncIterator, Awaitable, Callable, Iterable
from typing import TYPE_CHECKING, TypeAlias, cast

import anyio
import httpcore
import httpx

from fracm.errors import FracmError

if TYPE_CHECKING:
    from httpcore._backends.base import SOCKET_OPTION

__all__ = ["Resolver", "SafeNetworkBackend", "SafeTransport", "UnsafeDestinationError"]

Resolver: TypeAlias = Callable[[str, int], Awaitable[list[str]]]
"""Resolves a host and port to IP address strings."""


class UnsafeDestinationError(FracmError, httpx.TransportError):
    """The destination resolves to a non-public address, or resolution failed."""

    def __init__(self, message: str) -> None:
        super().__init__(message)


async def resolve_with_dns(host: str, port: int) -> list[str]:
    """Resolve ``host`` with the system resolver."""
    infos = await anyio.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return [str(info[4][0]) for info in infos]


def _is_public(address: str) -> bool:
    try:
        return ipaddress.ip_address(address.split("%", 1)[0]).is_global
    except ValueError:
        return False


class SafeNetworkBackend(httpcore.AsyncNetworkBackend):
    """A network backend that only connects to validated public addresses."""

    def __init__(
        self,
        *,
        allow_private_networks: bool = False,
        resolve: Resolver | None = None,
        inner: httpcore.AsyncNetworkBackend | None = None,
    ) -> None:
        self.allow_private_networks = allow_private_networks
        self._resolve = resolve or resolve_with_dns
        # httpcore exposes AnyIOBackend lazily, so type checkers cannot see its base class.
        self._inner = inner or cast("httpcore.AsyncNetworkBackend", httpcore.AnyIOBackend())

    async def _addresses(self, host: str, port: int) -> list[str]:
        try:
            ipaddress.ip_address(host)
        except ValueError:
            pass
        else:
            return [host]
        try:
            return await self._resolve(host, port)
        except OSError as exc:
            msg = f"could not resolve {host!r}"
            raise UnsafeDestinationError(msg) from exc

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[SOCKET_OPTION] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        """Connect to ``host`` only if every resolved address is public."""
        addresses = await self._addresses(host, port)
        if not addresses:
            msg = f"{host!r} did not resolve"
            raise UnsafeDestinationError(msg)
        if not self.allow_private_networks and not all(_is_public(a) for a in addresses):
            msg = f"{host!r} resolves to a non-public address"
            raise UnsafeDestinationError(msg)
        return await self._inner.connect_tcp(
            addresses[0],
            port,
            timeout=timeout,
            local_address=local_address,
            socket_options=socket_options,
        )

    async def connect_unix_socket(
        self,
        path: str,
        timeout: float | None = None,
        socket_options: Iterable[SOCKET_OPTION] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        """Refuse Unix sockets."""
        msg = "unix sockets are not allowed"
        raise UnsafeDestinationError(msg)

    async def sleep(self, seconds: float) -> None:
        """Delegate to the inner backend."""
        await self._inner.sleep(seconds)


class _ResponseStream(httpx.AsyncByteStream):
    def __init__(self, stream: Iterable[bytes] | AsyncIterable[bytes]) -> None:
        self._stream = stream

    async def __aiter__(self) -> AsyncIterator[bytes]:
        if isinstance(self._stream, AsyncIterable):
            async for part in self._stream:
                yield part
        else:  # pragma: no cover - httpcore's async pool always returns async streams
            for part in self._stream:
                yield part

    async def aclose(self) -> None:
        close = getattr(self._stream, "aclose", None)
        if close is not None:
            await close()


class SafeTransport(httpx.AsyncBaseTransport):
    """An httpx transport using :class:`SafeNetworkBackend` (no proxies, no environment)."""

    def __init__(
        self, backend: SafeNetworkBackend, *, ssl_context: ssl.SSLContext | None = None
    ) -> None:
        self._pool = httpcore.AsyncConnectionPool(
            ssl_context=ssl_context or ssl.create_default_context(),
            network_backend=backend,
            max_connections=20,
        )

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        """Send ``request`` through the safe connection pool."""
        if not isinstance(request.stream, httpx.AsyncByteStream):  # pragma: no cover
            msg = "SafeTransport only supports async request bodies"
            raise TypeError(msg)
        core_request = httpcore.Request(
            method=request.method,
            url=httpcore.URL(
                scheme=request.url.raw_scheme,
                host=request.url.raw_host,
                port=request.url.port,
                target=request.url.raw_path,
            ),
            headers=request.headers.raw,
            content=request.stream,
            extensions=request.extensions,
        )
        response = await self._pool.handle_async_request(core_request)
        return httpx.Response(
            status_code=response.status,
            headers=response.headers,
            stream=_ResponseStream(response.stream),
            extensions=response.extensions,  # pyright: ignore[reportUnknownMemberType, reportUnknownArgumentType]
        )

    async def aclose(self) -> None:
        """Close pooled connections."""
        await self._pool.aclose()
