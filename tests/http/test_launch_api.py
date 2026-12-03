from __future__ import annotations

import httpx
import pytest

from fracm.storage import InMemorySessionProvider
from tests.e2e.app import build_app
from tests.support.app import ADMIN
from tests.support.clients import AUTH

pytestmark = pytest.mark.anyio


async def post(body: object, headers: dict[str, str] | None = None) -> httpx.Response:
    server = await build_app(InMemorySessionProvider())
    transport = httpx.ASGITransport(server.app)
    async with httpx.AsyncClient(transport=transport, base_url=AUTH) as http:
        return await http.post(
            "/launches", json=body, headers=ADMIN if headers is None else headers
        )


async def test_create_launch() -> None:
    response = await post(
        {
            "client_id": "app",
            "user_id": "alice",
            "patient": "123",
            "fhirContext": [{"reference": "Appointment/1"}],
            "extensions": {"__x": 1},
            "ttl_seconds": 60,
        }
    )
    assert response.status_code == 201
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert set(body) == {"launch", "expires_at"}
    assert len(body["launch"]) >= 43


@pytest.mark.parametrize(
    "body",
    [
        {"client_id": "app", "fhirContext": [{"role": "https://x.org/r"}]},
        {"client_id": "app", "smart_style_url": "http://insecure"},
        {"client_id": "app", "ttl_seconds": 5},
        {"patient": "1"},
        ["not", "an", "object"],
    ],
)
async def test_invalid_launch_is_problem_json(body: object) -> None:
    response = await post(body)
    assert response.status_code == 400
    assert response.headers["content-type"] == "application/problem+json"


async def test_unparsable_json() -> None:
    server = await build_app(InMemorySessionProvider())
    transport = httpx.ASGITransport(server.app)
    async with httpx.AsyncClient(transport=transport, base_url=AUTH) as http:
        response = await http.post("/launches", content=b"{", headers=ADMIN)
    assert response.status_code == 400


async def test_unknown_client_is_404() -> None:
    response = await post({"client_id": "nobody"})
    assert response.status_code == 404


async def test_requires_authorization() -> None:
    response = await post({"client_id": "app"}, headers={})
    assert response.status_code == 401
