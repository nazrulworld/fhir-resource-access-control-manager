r"""Complete a SMART standalone launch against the demo server (the documentation quickstart).

Start ``examples/smart_server.py`` first (see its docstring). Run it::

    export FRACM_DEMO_ADMIN_TOKEN=change-me      # the same value the server uses
    uv run python examples/quickstart_launch.py

The script registers a public client, prints an authorization URL for you to open in a
browser, and asks for the address the browser was redirected to. It then exchanges the code for
an access token and prints the token response. Each step is a function so that the test suite
(``tests/e2e/test_quickstart_example.py``) can run the same code.

From a release download (``fracm-examples-X.Y.Z.zip``), run ``uv sync --locked`` in the
unpacked folder, then ``uv run python quickstart_launch.py``.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import secrets
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx

BASE = os.environ.get("FRACM_PUBLIC_URL", "http://localhost:8000")
REDIRECT_URI = "http://127.0.0.1:8765/callback"
SCOPE = "launch/patient openid fhirUser patient/*.rs"


# docs: start register
async def register_client(http: httpx.AsyncClient, admin_token: str) -> str:
    """Register a public SMART app through the admin API and return its ``client_id``."""
    response = await http.post(
        "/admin/clients",
        json={"client_name": "Quickstart app", "redirect_uris": [REDIRECT_URI], "scope": SCOPE},
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    response.raise_for_status()
    client_id: str = response.json()["client_id"]
    return client_id


# docs: end register


# docs: start authorize
@dataclass(frozen=True)
class AuthorizationRequest:
    """What the app keeps between sending the user away and getting the code back."""

    url: str
    state: str
    code_verifier: str


def authorization_request(client_id: str) -> AuthorizationRequest:
    """Build a standalone-launch authorization URL with PKCE ``S256``."""
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
    state = secrets.token_urlsafe(16)
    query = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": REDIRECT_URI,
        "scope": SCOPE,
        "state": state,
        "aud": f"{BASE}/fhir",  # the FHIR server the token is for (required by SMART)
        "code_challenge": challenge.rstrip(b"=").decode(),
        "code_challenge_method": "S256",
    }
    return AuthorizationRequest(f"{BASE}/authorize?{urlencode(query)}", state, verifier)


# docs: end authorize


# docs: start token
async def exchange_code(
    http: httpx.AsyncClient, client_id: str, request: AuthorizationRequest, redirected_to: str
) -> dict[str, Any]:
    """Check ``state`` and ``iss``, then exchange the code for tokens at ``/token``."""
    params = parse_qs(urlsplit(redirected_to).query)
    if params.get("state") != [request.state]:
        msg = "state does not match: this redirect is not the answer to our request"
        raise ValueError(msg)
    if params.get("iss") != [BASE]:  # RFC 9207: the answer comes from our server
        msg = f"unexpected issuer {params.get('iss')}"
        raise ValueError(msg)
    response = await http.post(
        "/token",
        data={
            "grant_type": "authorization_code",
            "code": params["code"][0],
            "redirect_uri": REDIRECT_URI,
            "code_verifier": request.code_verifier,
            "client_id": client_id,
        },
    )
    response.raise_for_status()
    tokens: dict[str, Any] = response.json()
    return tokens


# docs: end token


async def main() -> None:  # pragma: no cover - interactive
    """Run the quickstart interactively."""
    admin_token = os.environ.get("FRACM_DEMO_ADMIN_TOKEN", "change-me")
    async with httpx.AsyncClient(base_url=BASE) as http:
        client_id = await register_client(http, admin_token)
        request = authorization_request(client_id)
        print("Open this URL in a browser and sign in as alice / wonderland:\n")
        print(request.url, "\n")
        redirected_to = input("Paste the address you were redirected to: ").strip()
        tokens = await exchange_code(http, client_id, request, redirected_to)
        print(json.dumps(tokens, indent=2))


if __name__ == "__main__":  # pragma: no cover
    asyncio.run(main())
