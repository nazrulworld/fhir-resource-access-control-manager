"""OpenID Connect ID tokens (OIDC Core §2, §3.1.3.6; SMART sso-openid-connect)."""

from __future__ import annotations

import base64
import hashlib
import secrets
from datetime import timedelta
from typing import TYPE_CHECKING

from fracm.tokens.model import MintedToken

if TYPE_CHECKING:
    from datetime import datetime

    from pydantic import JsonValue

    from fracm.keys import KeyProvider

__all__ = ["at_hash", "mint_id_token"]


def at_hash(access_token: str) -> str:
    """Return the left half of SHA-256 of the token, base64url without padding (RS256)."""
    digest = hashlib.sha256(access_token.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest[: len(digest) // 2]).rstrip(b"=").decode()


async def mint_id_token(
    keys: KeyProvider,
    *,
    issuer: str,
    subject: str,
    client_id: str,
    issued_at: datetime,
    lifetime: int,
    auth_time: datetime,
    nonce: str | None = None,
    fhir_user: str | None = None,
    access_token: str | None = None,
) -> MintedToken:
    """Sign an ID token for ``client_id`` (its ``aud`` and ``azp``)."""
    expires_at = issued_at + timedelta(seconds=lifetime)
    jti = secrets.token_urlsafe(16)
    claims: dict[str, JsonValue] = {
        "iss": issuer,
        "sub": subject,
        "aud": client_id,
        "azp": client_id,
        "iat": int(issued_at.timestamp()),
        "exp": int(expires_at.timestamp()),
        "auth_time": int(auth_time.timestamp()),
        "jti": jti,
    }
    if nonce is not None:
        claims["nonce"] = nonce
    if fhir_user is not None:
        claims["fhirUser"] = fhir_user
    if access_token is not None:
        claims["at_hash"] = at_hash(access_token)
    signing = await keys.signing_key()
    token = await signing.sign({"typ": "JWT"}, claims)
    return MintedToken(token=token, jti=jti, issued_at=issued_at, expires_at=expires_at)
