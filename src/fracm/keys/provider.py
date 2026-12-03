"""The :class:`KeyProvider` extension point and the :class:`SigningKey` it hands out."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Protocol, TypeAlias

import anyio.to_thread
from joserfc import jwt

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from joserfc.jwk import RSAKey
    from pydantic import JsonValue

__all__ = ["KeyProvider", "PublicJwk", "SigningKey"]

PublicJwk: TypeAlias = "dict[str, JsonValue]"
"""A bare public JWK with ``kid``, ``use`` and ``alg``; never private members."""


@dataclass(frozen=True, slots=True)
class SigningKey:
    """A private signing key. Only :meth:`sign` uses the private material."""

    kid: str
    alg: str
    key: RSAKey = field(repr=False)

    async def sign(self, header: Mapping[str, JsonValue], claims: Mapping[str, JsonValue]) -> str:
        """Return a compact JWS of ``claims``.

        ``alg`` and ``kid`` are always set from this key, so ``alg=none`` is impossible. The
        RSA operation runs in a worker thread (Constitution V).
        """
        full_header = {**header, "alg": self.alg, "kid": self.kid}
        return await anyio.to_thread.run_sync(
            lambda: jwt.encode(full_header, dict(claims), self.key, algorithms=[self.alg])
        )


class KeyProvider(Protocol):
    """Supplies the active signing key and the published public keys (FR-020a)."""

    async def signing_key(self) -> SigningKey:
        """Return the key used to sign new tokens."""
        ...

    async def public_keys(self) -> Sequence[PublicJwk]:
        """Return the keys to publish at ``jwks_uri`` (next, active and retiring)."""
        ...
