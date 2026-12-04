"""SC-007 for feature 006: App State never leaks tokens, stored values or subject ids.

Every outcome runs with DEBUG logging and a recording event listener. Token values, extension
values and subject ids must not appear in logs, events, error bodies or ``repr``s.
"""

from __future__ import annotations

import json
import logging
from typing import TYPE_CHECKING

import pytest

from fracm.appstate import StateCode
from tests.support.app_state import A_KEYS, B_KEYS, DOCTOR, PATIENT_A, PATIENT_C, app_state_world

if TYPE_CHECKING:
    from fracm.appstate import AppStateEvent, AppStateResult

pytestmark = pytest.mark.anyio
SECRET = "s3cr3t-extension-value-0042"


class Recorder:
    def __init__(self) -> None:
        self.events: list[AppStateEvent] = []

    async def on_event(self, event: AppStateEvent) -> None:
        self.events.append(event)


def body(code: str, subject: str | None, **extra: object) -> bytes:
    system, _, value = code.partition("|")
    resource: dict[str, object] = {
        "resourceType": "Basic",
        "code": {"coding": [{"system": system, "code": value}]},
        "extension": [{"url": "https://a.example.org/k", "valueString": SECRET}],
        **extra,
    }
    if subject is not None:
        resource["subject"] = {"reference": subject}
    return json.dumps(resource).encode()


async def test_nothing_sensitive_leaks(caplog: pytest.LogCaptureFixture) -> None:
    world = await app_state_world()
    recorder = Recorder()
    service = world.service(events=[recorder])
    token = await world.token()
    intruder = await world.token(client_id="app-b")
    guessed = "opaque-guessed-token-value-1234567890"
    results: list[AppStateResult] = []
    with caplog.at_level(logging.DEBUG):
        created = await service.create(token, body(A_KEYS, PATIENT_A))
        assert created.body is not None
        record_id = str(created.body["id"])
        results += [
            await service.search(token, [("code", A_KEYS), ("subject", PATIENT_A)]),
            await service.search(intruder, [("code", A_KEYS), ("subject", PATIENT_A)]),
            await service.create(intruder, body(A_KEYS, PATIENT_C)),
            await service.create(token, body(A_KEYS, DOCTOR, unexpected=SECRET)),
            await service.create(token, body(A_KEYS, f"{PATIENT_A}x/{SECRET}")),
            await service.create(guessed, body(A_KEYS, PATIENT_A)),
            await service.create(None, body(A_KEYS, PATIENT_A)),
            await service.update(
                intruder, record_id, body(B_KEYS, PATIENT_A, id=record_id), 'W/"1"'
            ),
            await service.update(token, record_id, body(A_KEYS, PATIENT_A, id=record_id), SECRET),
            await service.search(token, [("code", SECRET), ("subject", PATIENT_A)]),
            await service.delete(intruder, record_id, 'W/"1"'),
        ]
    errors = [r for r in results if r.status >= 400]
    assert len(errors) == len(results) - 1
    sensitive = [token, intruder, guessed, SECRET, "Patient/a", "Patient/c", "Practitioner/b"]
    texts = [caplog.text, *(repr(e) for e in recorder.events)]
    texts += [json.dumps(r.body) + json.dumps(dict(r.headers)) for r in errors]
    stored = await world.store.search(StateCode.parse(A_KEYS), PATIENT_A)
    texts += [repr(r) for r in stored]
    for text in texts:
        for value in sensitive:
            assert value not in text, value
