"""Fetching and caching of client JWK Sets (FR-029, FR-030; research R6).

- HTTPS only (loopback ``http`` only when private networks are explicitly allowed).
- No redirects, a timeout, a maximum response size, and a JSON content type.
- Responses are cached no longer than their caching headers allow (default 5 minutes, at most
  1 hour). An expired entry is never served when a refetch fails.
- A missing ``kid`` triggers at most one refetch per ``min_refetch_interval``, so key
  rotation takes effect without waiting for the cache to expire.
- Concurrent requests for the same URL share one network fetch.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Protocol
from urllib.parse import urlsplit

import anyio
import httpx

from fracm.config import SIGNING_ALGORITHMS, JwksFetchSettings
from fracm.errors import FracmError
from fracm.jose.cache_control import lifetime_from_headers
from fracm.jose.jwks import JwksValidationError, validate_public_jwks
from fracm.jose.network import SafeNetworkBackend, SafeTransport

if TYPE_CHECKING:
    from collections.abc import Collection

    from joserfc.jwk import KeySet

    from fracm.clients.ports import Clock

__all__ = ["CachedKeySet", "InMemoryKeySetCache", "JwksFetcher", "KeySetCache", "KeysUnavailable"]

_JSON_TYPES = frozenset({"application/json", "application/jwk-set+json"})


class _UtcClock:
    def now(self) -> datetime:
        return datetime.now(UTC)


class KeysUnavailable(FracmError):
    """A JWK Set could not be fetched or was invalid."""


@dataclass(frozen=True, slots=True)
class CachedKeySet:
    """A cached JWK Set and when it stops being reusable."""

    keyset: KeySet
    fetched_at: datetime
    expires_at: datetime


class KeySetCache(Protocol):
    """Storage for fetched JWK Sets. Plug in a shared cache for multi-worker deployments."""

    async def get(self, url: str) -> CachedKeySet | None:
        """Return the cached entry for ``url``, if any."""
        ...

    async def set(self, url: str, entry: CachedKeySet) -> None:
        """Store the entry for ``url``."""
        ...


class InMemoryKeySetCache:
    """A per-process :class:`KeySetCache`."""

    def __init__(self) -> None:
        self._entries: dict[str, CachedKeySet] = {}

    async def get(self, url: str) -> CachedKeySet | None:
        """Return the cached entry for ``url``, if any."""
        return self._entries.get(url)

    async def set(self, url: str, entry: CachedKeySet) -> None:
        """Store the entry for ``url``."""
        self._entries[url] = entry


@dataclass
class _InFlight:
    done: anyio.Event = field(default_factory=anyio.Event)
    result: KeySet | None = None
    error: KeysUnavailable | None = None


def _kids(keyset: KeySet) -> set[str]:
    return {k.kid for k in keyset.keys if k.kid is not None}


class JwksFetcher:
    """Fetches client JWK Sets safely and caches them.

    Args:
        settings: Limits and cache lifetimes.
        cache: Where fetched key sets are kept. Defaults to an in-process cache.
        transport: An httpx transport. Defaults to :class:`SafeTransport`, which refuses
            non-public destinations unless ``settings.allow_private_networks``.
        clock: The time source.
        allowed_algs: Algorithms used to validate fetched keys (default: every algorithm
            fracm supports).
    """

    def __init__(
        self,
        settings: JwksFetchSettings | None = None,
        *,
        cache: KeySetCache | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        clock: Clock | None = None,
        allowed_algs: Collection[str] = SIGNING_ALGORITHMS,
    ) -> None:
        self.settings = settings or JwksFetchSettings()
        self.cache: KeySetCache = cache or InMemoryKeySetCache()
        self.clock: Clock = clock or _UtcClock()
        self.allowed_algs = tuple(allowed_algs)
        backend = SafeNetworkBackend(allow_private_networks=self.settings.allow_private_networks)
        self._client = httpx.AsyncClient(
            transport=transport or SafeTransport(backend),
            timeout=self.settings.timeout,
            follow_redirects=False,
            trust_env=False,
        )
        self._inflight: dict[str, _InFlight] = {}
        self._last_refetch: dict[str, datetime] = {}

    async def aclose(self) -> None:
        """Close the HTTP client."""
        await self._client.aclose()

    def _check_url(self, url: str) -> None:
        parts = urlsplit(url)
        if parts.scheme == "https":
            return
        if parts.scheme == "http" and self.settings.allow_private_networks:
            return
        msg = "JWK Set URLs must use https"
        raise KeysUnavailable(msg)

    async def _download(self, url: str) -> tuple[bytes, httpx.Headers]:
        try:
            async with self._client.stream(
                "GET", url, headers={"Accept": "application/json"}
            ) as response:
                if response.status_code != 200:
                    msg = f"JWK Set request returned HTTP {response.status_code}"
                    raise KeysUnavailable(msg)
                content_type = response.headers.get("content-type", "").split(";", 1)[0].strip()
                if content_type.lower() not in _JSON_TYPES:
                    msg = f"JWK Set has content type {content_type!r}"
                    raise KeysUnavailable(msg)
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    body.extend(chunk)
                    if len(body) > self.settings.max_bytes:
                        msg = f"JWK Set is larger than {self.settings.max_bytes} bytes"
                        raise KeysUnavailable(msg)
                return bytes(body), response.headers
        except httpx.HTTPError as exc:
            msg = f"could not fetch the JWK Set: {type(exc).__name__}"
            raise KeysUnavailable(msg) from exc

    async def _fetch(self, url: str) -> KeySet:
        self._check_url(url)
        body, headers = await self._download(url)
        try:
            keyset = validate_public_jwks(json.loads(body), allowed_algs=self.allowed_algs)
        except (ValueError, JwksValidationError) as exc:
            msg = "the fetched JWK Set is invalid"
            raise KeysUnavailable(msg) from exc
        now = self.clock.now()
        ttl = lifetime_from_headers(
            headers, now=now, default=self.settings.default_ttl, maximum=self.settings.max_ttl
        )
        await self.cache.set(url, CachedKeySet(keyset, now, now + timedelta(seconds=ttl)))
        return keyset

    async def _fetch_shared(self, url: str) -> KeySet:
        existing = self._inflight.get(url)
        if existing is not None:
            await existing.done.wait()
            if existing.error is not None:
                raise existing.error
            assert existing.result is not None  # noqa: S101 - set together with done
            return existing.result
        flight = _InFlight()
        self._inflight[url] = flight
        try:
            flight.result = await self._fetch(url)
            return flight.result
        except KeysUnavailable as exc:
            flight.error = exc
            raise
        finally:
            flight.done.set()
            del self._inflight[url]

    async def get(self, url: str, *, refresh_for_kid: str | None = None) -> KeySet:
        """Return the JWK Set at ``url``, from the cache while it is fresh.

        Args:
            url: The client's registered JWK Set URL.
            refresh_for_kid: A ``kid`` the caller is looking for. If the cached set lacks it,
                the set is refetched, at most once per ``min_refetch_interval``.

        Raises:
            KeysUnavailable: If the set cannot be fetched or is invalid. Expired entries are
                never served.
        """
        now = self.clock.now()
        entry = await self.cache.get(url)
        if entry is not None and entry.expires_at > now:
            if refresh_for_kid is None or refresh_for_kid in _kids(entry.keyset):
                return entry.keyset
            last = self._last_refetch.get(url)
            interval = timedelta(seconds=self.settings.min_refetch_interval)
            if last is not None and now - last < interval:
                return entry.keyset
            self._last_refetch[url] = now
        return await self._fetch_shared(url)
