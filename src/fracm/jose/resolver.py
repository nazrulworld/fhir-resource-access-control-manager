"""Client key resolution for ``private_key_jwt`` (FR-028).

This follows SMART App Launch v2.2.0 client-confidential-asymmetric.html, "Signature
Verification":

1. If the JWT header has ``jku``, it must equal the client's registered JWK Set URL. Otherwise
   verification fails without contacting that URL.
2. Without ``jku``, use the registered JWK Set URL or the inline JWK Set.
3. Select exactly one key whose ``kid`` matches and whose ``kty`` fits ``alg``. Zero or several
   matches fail.
"""

from __future__ import annotations

from enum import StrEnum
from typing import TYPE_CHECKING, cast

from joserfc.jwk import ECKey, KeySet, RSAKey

from fracm.clients import ClientService, ClientUnavailable
from fracm.errors import FracmError
from fracm.jose.fetcher import JwksFetcher, KeysUnavailable
from fracm.jose.jwks import key_fits_algorithm

if TYPE_CHECKING:
    from collections.abc import Mapping

__all__ = ["ClientKeyResolver", "KeyResolutionCode", "KeyResolutionError"]


class KeyResolutionCode(StrEnum):
    """Why a key could not be resolved."""

    JKU_MISMATCH = "jku-mismatch"
    JKU_NOT_ALLOWED = "jku-not-allowed"
    KEYS_UNAVAILABLE = "keys-unavailable"
    KEY_NOT_FOUND = "key-not-found"
    CLIENT_UNAVAILABLE = "client-unavailable"


class KeyResolutionError(FracmError):
    """No verification key could be selected. Token endpoints answer ``invalid_client``."""

    def __init__(self, code: KeyResolutionCode) -> None:
        super().__init__(str(code))
        self.code = code


def _select(keyset: KeySet, kid: str, alg: str) -> RSAKey | ECKey | None:
    matches = [
        k
        for k in keyset.keys
        if isinstance(k, RSAKey | ECKey) and k.kid == kid and key_fits_algorithm(k, alg)
    ]
    return matches[0] if len(matches) == 1 else None


class ClientKeyResolver:
    """Resolves the verification key for a client assertion."""

    def __init__(self, clients: ClientService, fetcher: JwksFetcher) -> None:
        self.clients = clients
        self.fetcher = fetcher

    async def resolve(
        self, client_id: str, *, kid: str, alg: str, jku: str | None = None
    ) -> RSAKey | ECKey:
        """Return the single public key that may verify an assertion from ``client_id``.

        Raises:
            KeyResolutionError: With a :class:`KeyResolutionCode`.
        """
        try:
            client = await self.clients.get_active(client_id)
        except ClientUnavailable:
            raise KeyResolutionError(KeyResolutionCode.CLIENT_UNAVAILABLE) from None
        if jku is not None:
            if client.jwks_uri is None:
                raise KeyResolutionError(KeyResolutionCode.JKU_NOT_ALLOWED)
            if jku != client.jwks_uri:
                raise KeyResolutionError(KeyResolutionCode.JKU_MISMATCH)
        if client.jwks_uri is not None:
            try:
                key = _select(await self.fetcher.get(client.jwks_uri), kid, alg)
                if key is None:
                    refreshed = await self.fetcher.get(client.jwks_uri, refresh_for_kid=kid)
                    key = _select(refreshed, kid, alg)
            except KeysUnavailable:
                raise KeyResolutionError(KeyResolutionCode.KEYS_UNAVAILABLE) from None
        elif client.jwks is not None:
            inline = KeySet.import_key_set(cast("Mapping[str, object]", client.jwks))  # type: ignore[arg-type]
            key = _select(inline, kid, alg)
        else:
            key = None
        if key is None:
            raise KeyResolutionError(KeyResolutionCode.KEY_NOT_FOUND)
        return key
