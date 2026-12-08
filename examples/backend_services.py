r"""A SMART backend service obtains a ``system/`` token from the demo server (docs guide).

Start ``examples/smart_server.py`` first (see its docstring). Run it::

    export FRACM_DEMO_ADMIN_TOKEN=change-me      # the same value the server uses
    uv run python examples/backend_services.py

The script creates an ES384 key pair, registers a backend client with the public key, signs a
``private_key_jwt`` assertion and exchanges it for an access token with the
``client_credentials`` grant. ``tests/e2e/test_backend_services_example.py`` runs the same code.

From a release download (``fracm-examples-X.Y.Z.zip``), run ``uv sync --locked`` in the
unpacked folder, then ``uv run python backend_services.py``.
"""

from __future__ import annotations

import asyncio
import json
import os
import time
import uuid
from typing import Any

import httpx
from joserfc import jwt
from joserfc.jwk import ECKey

BASE = os.environ.get("FRACM_PUBLIC_URL", "http://localhost:8000")
TOKEN_URL = f"{BASE}/token"
SCOPE = "system/Observation.rs"


# docs: start register
def generate_key() -> ECKey:
    """Create the client's key pair. Keep the private key secret; register only the public one."""
    return ECKey.generate_key("P-384", parameters={"alg": "ES384", "use": "sig"}, auto_kid=True)


async def register_backend_client(http: httpx.AsyncClient, admin_token: str, key: ECKey) -> str:
    """Register a backend service that authenticates with ``private_key_jwt``."""
    response = await http.post(
        "/admin/clients",
        json={
            "client_name": "Nightly export",
            "grant_types": ["client_credentials"],
            "token_endpoint_auth_method": "private_key_jwt",
            "jwks": {"keys": [key.as_dict(private=False)]},
            "scope": SCOPE,
        },
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    response.raise_for_status()
    client_id: str = response.json()["client_id"]
    return client_id


# docs: end register


# docs: start assertion
def client_assertion(key: ECKey, client_id: str) -> str:
    """Sign a one-time assertion: issuer and subject are the client, audience the token URL."""
    now = int(time.time())
    claims = {
        "iss": client_id,
        "sub": client_id,
        "aud": TOKEN_URL,
        "exp": now + 240,  # at most five minutes ahead
        "jti": str(uuid.uuid4()),  # never reused: the server rejects replays
    }
    header = {"alg": "ES384", "kid": key.kid, "typ": "JWT"}
    return jwt.encode(header, claims, key, algorithms=["ES384"])


# docs: end assertion


# docs: start token
async def request_token(http: httpx.AsyncClient, key: ECKey, client_id: str) -> dict[str, Any]:
    """Exchange a fresh assertion for a ``system/`` access token."""
    response = await http.post(
        "/token",
        data={
            "grant_type": "client_credentials",
            "scope": SCOPE,
            "client_assertion_type": "urn:ietf:params:oauth:client-assertion-type:jwt-bearer",
            "client_assertion": client_assertion(key, client_id),
        },
    )
    response.raise_for_status()
    tokens: dict[str, Any] = response.json()
    return tokens


# docs: end token


async def main() -> None:  # pragma: no cover - interactive
    """Register a backend service and print its token response."""
    admin_token = os.environ.get("FRACM_DEMO_ADMIN_TOKEN", "change-me")
    key = generate_key()
    async with httpx.AsyncClient(base_url=BASE) as http:
        client_id = await register_backend_client(http, admin_token, key)
        print(json.dumps(await request_token(http, key, client_id), indent=2))


if __name__ == "__main__":  # pragma: no cover
    asyncio.run(main())
