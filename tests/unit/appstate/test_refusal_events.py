"""Every refusal after authentication emits a complete audit event (feature 006 FR-017; T034)."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest

from fracm.appstate import AppStateEvent, AppStateEventType
from tests.support.app_state import (
    A_KEYS,
    B_KEYS,
    PATIENT_A,
    app_state_settings,
    app_state_world,
)

if TYPE_CHECKING:
    from fracm.appstate import AppStateResult

pytestmark = pytest.mark.anyio


class Recorder:
    def __init__(self) -> None:
        self.events: list[AppStateEvent] = []

    async def on_event(self, event: AppStateEvent) -> None:
        self.events.append(event)


def body(code: str, record_id: str | None = None) -> bytes:
    system, _, value = code.partition("|")
    resource: dict[str, object] = {
        "resourceType": "Basic",
        "code": {"coding": [{"system": system, "code": value}]},
        "subject": {"reference": PATIENT_A},
    }
    if record_id is not None:
        resource["id"] = record_id
    return json.dumps(resource).encode()


async def test_each_refusal_names_client_user_interaction_code_and_reason() -> None:
    world = await app_state_world()
    recorder = Recorder()
    service = world.service(
        settings=app_state_settings(max_records_per_subject=1), events=[recorder]
    )
    token = await world.token()
    intruder = await world.token(client_id="app-b")
    created = await service.create(token, body(A_KEYS))
    assert created.body is not None
    record_id = str(created.body["id"])
    recorder.events.clear()

    cases: list[tuple[AppStateResult, str, str, str | None, str | None]] = [
        # (result, client, interaction, code, reason)
        (await service.create(token, body(A_KEYS)), "app-a", "create", A_KEYS, "cap-reached"),
        (
            await service.update(token, record_id, body(A_KEYS, record_id), 'W/"9"'),
            "app-a",
            "update",
            A_KEYS,
            "precondition",
        ),
        (
            await service.update(token, record_id, body(A_KEYS, record_id), None),
            "app-a",
            "update",
            A_KEYS,
            "precondition",
        ),
        (
            await service.delete(token, record_id, 'W/"9"'),
            "app-a",
            "delete",
            A_KEYS,
            "precondition",
        ),
        (await service.delete(token, "missing", 'W/"1"'), "app-a", "delete", None, "precondition"),
        (
            await service.delete(intruder, record_id, 'W/"1"'),
            "app-b",
            "delete",
            A_KEYS,
            "precondition",
        ),
        (
            await service.update(intruder, record_id, body(B_KEYS, record_id), 'W/"1"'),
            "app-b",
            "update",
            B_KEYS,
            "precondition",
        ),
        (
            await service.search(token, [("code", "no-bar"), ("subject", PATIENT_A)]),
            "app-a",
            "search",
            None,
            "invalid",
        ),
        (
            await service.search(intruder, [("code", A_KEYS), ("subject", PATIENT_A)]),
            "app-b",
            "search",
            A_KEYS,
            "forbidden",
        ),
        (await service.create(token, b"{}"), "app-a", "create", None, "invalid"),
    ]
    assert len(recorder.events) == len(cases)
    for event, (result, client, interaction, code, reason) in zip(
        recorder.events, cases, strict=True
    ):
        assert result.status >= 400
        assert event.type is AppStateEventType.REFUSED
        assert (event.client_id, event.user, event.interaction) == (client, "alice", interaction)
        assert (event.code, event.reason) == (code, reason)
        if code is not None:
            assert event.subject_type == "Patient"
    by_reason = {e.reason: e for e in recorder.events}
    assert by_reason["cap-reached"].context == "patient"


async def test_refusals_before_authentication_have_no_client() -> None:
    world = await app_state_world()
    recorder = Recorder()
    service = world.service(events=[recorder])
    await service.create(None, body(A_KEYS))
    await service.create("not-a-token", body(A_KEYS))
    assert [(e.client_id, e.reason) for e in recorder.events] == [
        (None, "no-token"),
        (None, "invalid-token"),
    ]
