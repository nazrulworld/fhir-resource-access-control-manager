"""Conformance checks for the resource-server guard statements (feature 005).

Behavioural tests in ``tests/unit/guard`` and ``tests/e2e`` carry the statement ids.
"""

from __future__ import annotations

import tomllib
from pathlib import Path

CATALOGUE = Path(__file__).parent / "guard.toml"


def test_catalogue_is_well_formed() -> None:
    data = tomllib.loads(CATALOGUE.read_text(encoding="utf-8"))
    assert data["feature"] == "005-resource-server-guard"
    ids = [s["id"] for s in data["statement"]]
    assert len(ids) == len(set(ids))
    assert all(s["level"] in {"SHALL", "SHOULD", "MUST"} for s in data["statement"])
    assert all(s["text"] and s["section"] for s in data["statement"])


# --- end to end over the reference FHIR server (T019) -----------------------------------------

import httpx  # noqa: E402
import pytest  # noqa: E402

from tests.support.guard import GuardedApp, guarded_app, token_factory  # noqa: E402

BASE = "https://ehr.example.org"


async def _status(app: GuardedApp, token: str, method: str, path: str, **kwargs: object) -> int:
    transport = httpx.ASGITransport(app)
    async with httpx.AsyncClient(transport=transport, base_url=BASE) as http:
        headers = {"Authorization": f"Bearer {token}"}
        response = await http.request(method, path, headers=headers, **kwargs)  # type: ignore[arg-type]
        return response.status_code


@pytest.mark.anyio
@pytest.mark.smart("SMART-GUARD-01")
@pytest.mark.smart("SMART-GUARD-02")
@pytest.mark.smart("SMART-GUARD-05")
async def test_resource_scopes_end_to_end() -> None:
    f = await token_factory()
    app = guarded_app(f)
    v2 = await f.user("patient/Observation.rs", patient="p1")
    v1 = await f.user("patient/Observation.read", patient="p1")
    wildcard = await f.user("patient/*.rs", patient="p1")
    for token in (v2, v1, wildcard):
        assert await _status(app, token, "GET", "/r4/Observation/o1") == 200
        assert await _status(app, token, "DELETE", "/r4/Observation/o1") == 403
    assert await _status(app, v2, "GET", "/r4/Encounter/e1") == 403
    assert await _status(app, wildcard, "GET", "/r4/Encounter/e1") == 200


@pytest.mark.anyio
@pytest.mark.smart("SMART-GUARD-06")
@pytest.mark.smart("SMART-GUARD-07")
async def test_user_and_system_contexts_end_to_end() -> None:
    f = await token_factory()
    app = guarded_app(f)
    user = await f.user("user/Observation.rs", fhir_user="Practitioner/dr")
    assert await _status(app, user, "GET", "/r4/Observation/o3") == 403
    backend = await f.backend("system/Observation.rs")
    assert await _status(app, backend, "GET", "/r4/Observation/o3") == 200
    assert await _status(app, backend, "GET", "/r4/Patient/p1") == 403
