from __future__ import annotations

import httpx
import pytest
from fastapi import FastAPI

from fracm.keys import StaticKeyProvider
from fracm.keys.router import jwks_router
from tests.support.keys import rsa_key

pytestmark = pytest.mark.anyio


async def test_jwks_endpoint() -> None:
    keys = StaticKeyProvider(dict(rsa_key().as_dict(private=True)))
    app = FastAPI()
    app.include_router(jwks_router(keys, path="/.well-known/jwks.json"))
    transport = httpx.ASGITransport(app)
    async with httpx.AsyncClient(transport=transport, base_url="https://auth.example.org") as http:
        response = await http.get("/.well-known/jwks.json")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    assert response.headers["cache-control"] == "public, max-age=300"
    assert response.headers["access-control-allow-origin"] == "*"
    body = response.json()
    assert [k["kid"] for k in body["keys"]] == ["rsa-1"]
    assert "d" not in body["keys"][0]
