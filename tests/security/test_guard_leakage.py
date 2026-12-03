"""SC-008 for feature 005: no token value leaks from the guard.

Every refusal and allow path runs with DEBUG logging and a recording event listener. Token
values must not appear in logs, events or response bodies; ``jti`` values and token digests
must not appear in logs or events either.
"""

from __future__ import annotations

import hashlib
import json
import logging
from typing import TYPE_CHECKING

import httpx
import pytest
from joserfc import jws

from fracm.clients import ClientStatus
from tests.support.guard import guarded_app, token_factory

if TYPE_CHECKING:
    from fracm.guard import GuardEvent

pytestmark = pytest.mark.anyio


class Recorder:
    def __init__(self) -> None:
        self.events: list[GuardEvent] = []

    async def on_event(self, event: GuardEvent) -> None:
        self.events.append(event)


def _jti(token: str) -> str:
    return str(json.loads(jws.extract_compact(token.encode()).payload)["jti"])


async def test_no_token_values_in_logs_events_or_bodies(caplog: pytest.LogCaptureFixture) -> None:
    f = await token_factory()
    recorder = Recorder()
    app = guarded_app(f, events=[recorder])
    patient = await f.user("patient/*.rs patient/Observation.rs?category=laboratory", patient="p1")
    backend = await f.backend("system/Observation.rs")
    disabled = await f.user("patient/*.rs", patient="p1", client_id="other")
    await f.clients.set_status("other", ClientStatus.DISABLED, actor=None)
    revoked = await f.user("patient/*.rs", patient="p1")
    await f.tokens.revoke_access_token(_jti(revoked))
    secrets = [patient, backend, disabled, revoked, "opaque-guessed-token-value-1234567890"]
    requests: list[tuple[str, str, str]] = [
        (patient, "GET", "/r4/Observation"),
        (patient, "GET", "/r4/Observation/o3"),
        (patient, "GET", "/r4/Patient/p2"),
        (patient, "DELETE", "/r4/Observation/o1"),
        (backend, "GET", "/r4/Observation"),
        (backend, "GET", "/r4/Patient/p1"),
        (disabled, "GET", "/r4/Observation"),
        (revoked, "GET", "/r4/Observation"),
        (secrets[-1], "GET", "/r4/Observation"),
        (patient, "GET", "/r4/NotAType"),
    ]
    bodies: list[bytes] = []
    with caplog.at_level(logging.DEBUG):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="https://ehr.example.org"
        ) as http:
            for token, method, path in requests:
                response = await http.request(
                    method, path, headers={"Authorization": f"Bearer {token}"}
                )
                bodies.append(response.content + str(dict(response.headers)).encode())
            query = await http.get("/r4/Observation", params={"access_token": patient})
            bodies.append(query.content + str(dict(query.headers)).encode())
    logs = "\n".join(r.getMessage() for r in caplog.records if not r.name.startswith("httpx"))
    events = repr(recorder.events)
    assert len(recorder.events) == len(requests) + 1
    for secret in secrets:
        assert secret not in logs
        assert secret not in events
        assert all(secret.encode() not in body for body in bodies)
    hidden = [_jti(t) for t in (patient, backend, revoked)]
    hidden += [hashlib.sha256(t.encode()).hexdigest() for t in secrets]
    for value in hidden:
        assert value not in logs
        assert value not in events
