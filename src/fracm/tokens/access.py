"""RFC 9068 JWT access tokens (research R3)."""

from __future__ import annotations

import secrets
from datetime import timedelta
from typing import TYPE_CHECKING

from fracm.tokens.model import MintedToken

if TYPE_CHECKING:
    from datetime import datetime

    from pydantic import JsonValue

    from fracm.keys import KeyProvider

__all__ = ["mint_access_token"]


async def mint_access_token(
    keys: KeyProvider,
    *,
    issuer: str,
    subject: str,
    audience: str,
    client_id: str,
    scope: str,
    issued_at: datetime,
    lifetime: int,
    auth_time: datetime | None = None,
    patient: str | None = None,
    encounter: str | None = None,
    fhir_user: str | None = None,
) -> MintedToken:
    """Sign an access token with header ``typ: at+jwt`` (RFC 9068 §2.1).

    ``aud`` is the FHIR base URL. The full ``fhirContext`` is not put in the token, to keep it
    small; it is in the token response and the token record.
    """
    jti = secrets.token_urlsafe(16)
    expires_at = issued_at + timedelta(seconds=lifetime)
    claims: dict[str, JsonValue] = {
        "iss": issuer,
        "sub": subject,
        "aud": audience,
        "client_id": client_id,
        "scope": scope,
        "iat": int(issued_at.timestamp()),
        "exp": int(expires_at.timestamp()),
        "jti": jti,
    }
    optional: dict[str, str | int | None] = {
        "auth_time": None if auth_time is None else int(auth_time.timestamp()),
        "patient": patient,
        "encounter": encounter,
        "fhirUser": fhir_user,
    }
    claims.update({k: v for k, v in optional.items() if v is not None})
    signing = await keys.signing_key()
    token = await signing.sign({"typ": "at+jwt"}, claims)
    return MintedToken(token=token, jti=jti, issued_at=issued_at, expires_at=expires_at)
