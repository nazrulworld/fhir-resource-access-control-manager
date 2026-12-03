"""Building ``private_key_jwt`` client assertions for tests."""

from __future__ import annotations

import time
import uuid
from typing import TYPE_CHECKING, Any

from joserfc import jwt

if TYPE_CHECKING:
    from joserfc.jwk import ECKey, RSAKey

TOKEN_URL = "https://auth.example.org/token"


def assertion(
    key: RSAKey | ECKey,
    client_id: str,
    *,
    alg: str | None = None,
    header: dict[str, Any] | None = None,
    now: float | None = None,
    **claims: Any,
) -> str:
    """Sign an assertion; ``claims`` override the defaults (None removes a claim)."""
    issued = time.time() if now is None else now
    chosen = alg or ("ES384" if key.key_type == "EC" else "RS384")
    body: dict[str, Any] = {
        "iss": client_id,
        "sub": client_id,
        "aud": TOKEN_URL,
        "exp": int(issued) + 240,
        "iat": int(issued),
        "jti": str(uuid.uuid4()),
    }
    body.update(claims)
    body = {k: v for k, v in body.items() if v is not None}
    head: dict[str, Any] = {"alg": chosen, "kid": key.kid, "typ": "JWT"}
    head.update(header or {})
    head = {k: v for k, v in head.items() if v is not None}
    return jwt.encode(head, body, key, algorithms=[chosen])
