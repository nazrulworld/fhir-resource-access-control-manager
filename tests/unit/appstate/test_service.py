"""The App State service: round trip, versions and limits (feature 006 US1, US5; T012, T025)."""

from __future__ import annotations

import json
from collections import Counter
from typing import TYPE_CHECKING, cast

import anyio
import pytest

from fracm.appstate import AppStateEvent, AppStateEventType, AppStateService
from fracm.guard import AuthorizationServerUnavailable
from tests.support.app_state import (
    A_CONFIG,
    A_KEYS,
    A_PREFS,
    APP_STATE_URL,
    DOCTOR,
    PATIENT_A,
    PATIENT_C,
    A,
    app_state_settings,
    app_state_world,
)
from tests.support.clients import R4, R5

if TYPE_CHECKING:
    from pydantic import JsonValue

    from fracm.guard import ValidatedToken

pytestmark = pytest.mark.anyio


def basic(code: str, subject: str | None = None, **extra: JsonValue) -> bytes:
    system, _, value = code.partition("|")
    resource: dict[str, JsonValue] = {
        "resourceType": "Basic",
        "code": {"coding": [{"system": system, "code": value}]},
        "extension": [{"url": f"{A}/display-preferences-v2", "valueString": '{"zoom": 1.5}'}],
    }
    if subject is not None:
        resource["subject"] = {"reference": subject}
    resource.update(extra)
    return json.dumps(resource).encode()


class Recorder:
    def __init__(self) -> None:
        self.events: list[AppStateEvent] = []

    async def on_event(self, event: AppStateEvent) -> None:
        self.events.append(event)


@pytest.mark.smart("SMART-APPSTATE-03")
@pytest.mark.smart("SMART-APPSTATE-09")
@pytest.mark.smart("SMART-APPSTATE-10")
@pytest.mark.smart("SMART-APPSTATE-11")
@pytest.mark.smart("SMART-APPSTATE-12")
async def test_round_trip_for_the_apps_user() -> None:
    world = await app_state_world()
    recorder = Recorder()
    service = world.service(events=[recorder])
    token = await world.token()

    created = await service.create(token, basic(A_PREFS, DOCTOR))
    assert created.status == 201
    assert created.body is not None
    record_id = str(created.body["id"])
    assert created.headers["ETag"] == 'W/"1"'
    assert created.headers["Location"] == f"{APP_STATE_URL}/Basic/{record_id}/_history/1"
    assert created.headers["Cache-Control"] == "no-store"
    meta = created.body["meta"]
    assert isinstance(meta, dict)
    assert meta["versionId"] == "1"
    assert str(meta["lastUpdated"]).endswith("Z")
    sent = json.loads(basic(A_PREFS, DOCTOR))
    assert {k: v for k, v in created.body.items() if k not in {"id", "meta"}} == sent  # SC-003

    found = await service.search(token, [("code", A_PREFS), ("subject", DOCTOR)])
    assert found.status == 200
    assert found.body is not None
    assert found.body["type"] == "searchset"
    assert found.body["total"] == 1
    [entry] = cast("list[dict[str, JsonValue]]", found.body["entry"])
    assert entry["fullUrl"] == f"{APP_STATE_URL}/Basic/{record_id}"
    assert entry["search"] == {"mode": "match"}
    assert entry["resource"] == created.body

    changed = basic(A_PREFS, DOCTOR, id=record_id)
    updated = await service.update(token, record_id, changed, 'W/"1"')
    assert updated.status == 200
    assert updated.headers["ETag"] == 'W/"2"'
    for stale in ('W/"1"', None, "*", 'W/"x"', '"2', "2"):
        assert (await service.update(token, record_id, changed, stale)).status == 412
    assert (await service.update(token, record_id, changed, '"2"')).headers["ETag"] == 'W/"3"'

    assert (await service.delete(token, record_id, 'W/"2"')).status == 412
    deleted = await service.delete(token, record_id, 'W/"3"')
    assert (deleted.status, deleted.body) == (204, None)
    after = await service.search(token, [("code", A_PREFS), ("subject", DOCTOR)])
    assert after.body is not None
    assert after.body["total"] == 0
    assert (await service.update(token, record_id, changed, 'W/"3"')).status == 412
    assert (await service.delete(token, record_id, 'W/"3"')).status == 412
    assert (await service.delete(token, record_id, None)).status == 412

    kinds = [e.type for e in recorder.events]
    assert kinds[:3] == [
        AppStateEventType.CREATED,
        AppStateEventType.SEARCHED,
        AppStateEventType.UPDATED,
    ]
    assert AppStateEventType.DELETED in kinds
    created_event = recorder.events[0]
    assert (created_event.client_id, created_event.user) == ("app-a", "alice")
    assert (created_event.code, created_event.subject_type, created_event.context) == (
        A_PREFS,
        "Practitioner",
        "user",
    )


@pytest.mark.smart("SMART-APPSTATE-12")
async def test_global_state_is_separate_from_subject_state() -> None:
    world = await app_state_world()
    service = world.service()
    admin = await world.token(client_id="admin-app", patient=None, fhir_user=None)
    created = await service.create(admin, basic(A_CONFIG))
    assert created.status == 201, created.body
    found = await service.search(admin, [("code", A_CONFIG), ("subject:missing", "true")])
    assert found.body is not None
    assert found.body["total"] == 1
    by_subject = await service.search(admin, [("code", A_CONFIG), ("subject", DOCTOR)])
    assert by_subject.status == 403  # user state of this code is not trusted to admin-app


async def test_patient_state_and_mounting_under_the_fhir_base() -> None:
    world = await app_state_world()
    service = world.service(settings=app_state_settings(url=None))
    token = await world.token()
    created = await service.create(token, basic(A_KEYS, PATIENT_A))
    assert created.status == 201
    assert created.headers["Location"].startswith(f"{R4}/Basic/")


async def test_tokens() -> None:
    world = await app_state_world()
    service = world.service()
    missing = await service.create(None, basic(A_PREFS, DOCTOR))
    assert missing.status == 401
    assert missing.headers["WWW-Authenticate"] == 'Bearer realm="appstate"'
    bad = await service.search("not-a-token", [("code", A_PREFS), ("subject", DOCTOR)])
    assert bad.status == 401
    assert 'error="invalid_token"' in bad.headers["WWW-Authenticate"]
    elsewhere = await world.token(aud="https://ehr.example.org/r4-other")
    assert (await service.create(elsewhere, basic(A_PREFS, DOCTOR))).status == 401


class Unavailable:
    async def validate(
        self, token: str, *, audience: str | None = None, audiences: object = ()
    ) -> ValidatedToken:
        del token, audience, audiences
        msg = "down"
        raise AuthorizationServerUnavailable(msg)


async def test_unreachable_authorization_server_fails_closed() -> None:
    world = await app_state_world()
    service = world.service(validator=Unavailable())
    result = await service.delete("tk9f3", "id1", 'W/"1"')
    assert result.status == 503
    assert result.headers["Retry-After"] == "5"


async def test_deleted_clients_have_no_trust() -> None:
    world = await app_state_world()
    service = world.service()
    token = await world.token()
    await world.tokens.clients.delete("app-a", actor=None)
    # the token is no longer active once its client is gone, so the validator refuses it
    assert (await service.create(token, basic(A_PREFS, DOCTOR))).status == 401


def test_service_needs_fhir_bases() -> None:
    with pytest.raises(ValueError, match="fhir_base_urls"):
        AppStateService(
            settings=app_state_settings(fhir_base_urls=()),
            store=None,  # type: ignore[arg-type]
            validator=None,  # type: ignore[arg-type]
            clients=None,  # type: ignore[arg-type]
        )


# --- record cap (US5, T025) -------------------------------------------------------------------


@pytest.mark.smart("SMART-APPSTATE-16")
async def test_record_cap_per_subject() -> None:
    world = await app_state_world()
    service = world.service(settings=app_state_settings(max_records_per_subject=2))
    token = await world.token()
    for _ in range(2):
        assert (await service.create(token, basic(A_KEYS, PATIENT_A))).status == 201
    refused = await service.create(token, basic(A_KEYS, PATIENT_A))
    assert refused.status == 422
    assert refused.body is not None
    assert refused.body["issue"] == [
        {
            "severity": "error",
            "code": "business-rule",
            "diagnostics": "the record limit for this subject is reached",
        }
    ]
    other = await service.search(token, [("code", A_KEYS), ("subject", PATIENT_A)])
    assert other.body is not None
    assert other.body["total"] == 2
    # another subject, and codes the app does not trust, do not count
    assert (await service.create(token, basic(f"{A}|other", DOCTOR))).status == 201


async def test_record_cap_for_global_state_and_minimum_of_one() -> None:
    world = await app_state_world()
    service = world.service(
        settings=app_state_settings(max_global_records=1, max_records_per_subject=1)
    )
    admin = await world.token(client_id="admin-app", patient=None, fhir_user=None)
    assert (await service.create(admin, basic(A_CONFIG))).status == 201
    assert (await service.create(admin, basic(A_CONFIG))).status == 422
    token = await world.token()
    assert (await service.create(token, basic(A_KEYS, PATIENT_A))).status == 201
    assert (await service.create(token, basic(A_KEYS, PATIENT_C))).status == 403


# --- races and registry edge cases -------------------------------------------------------------


async def test_a_lost_race_is_a_precondition_failure() -> None:
    """The store's compare-and-set is the final word, even after the checks passed (FR-005)."""
    from fracm.appstate import AppStateRecord, InMemoryAppStateStore  # noqa: PLC0415

    class Racing(InMemoryAppStateStore):
        async def update(self, record: AppStateRecord, *, expected_version: int) -> bool:
            del record, expected_version
            return False  # another writer won in between

        async def delete(self, record_id: str, *, expected_version: int) -> bool:
            del record_id, expected_version
            return False

    world = await app_state_world()
    world.store = Racing()
    service = world.service()
    token = await world.token()
    created = await service.create(token, basic(A_PREFS, DOCTOR))
    assert created.body is not None
    record_id = str(created.body["id"])
    changed = basic(A_PREFS, DOCTOR, id=record_id)
    assert (await service.update(token, record_id, changed, 'W/"1"')).status == 412
    assert (await service.delete(token, record_id, 'W/"1"')).status == 412


async def test_a_client_missing_from_the_registry_has_no_trust() -> None:
    from datetime import UTC, datetime  # noqa: PLC0415

    from fracm.context import LaunchContext  # noqa: PLC0415
    from fracm.guard import ValidatedToken  # noqa: PLC0415
    from fracm.scopes import parse_scopes  # noqa: PLC0415

    class Ghost:
        async def validate(
            self, token: str, *, audience: str | None = None, audiences: object = ()
        ) -> ValidatedToken:
            del token, audience, audiences
            return ValidatedToken(
                client_id="ghost",
                scopes=parse_scopes("patient/Basic.cruds"),
                subject="alice",
                audience=R4,
                expires_at=datetime(2030, 1, 1, tzinfo=UTC),
                launch=LaunchContext(patient="a"),
            )

    world = await app_state_world()
    service = world.service(validator=Ghost())
    assert (await service.create("tk9f3", basic(A_KEYS, PATIENT_A))).status == 403


async def test_the_memory_store_refuses_duplicate_ids() -> None:
    from datetime import UTC, datetime  # noqa: PLC0415

    from fracm.appstate import AppStateRecord, InMemoryAppStateStore, StateCode  # noqa: PLC0415

    store = InMemoryAppStateStore()
    record = AppStateRecord("r1", 1, StateCode(A, "k"), None, {}, datetime(2026, 12, 4, tzinfo=UTC))
    await store.create(record)
    with pytest.raises(ValueError, match="already exists"):
        await store.create(record)


async def test_concurrent_creates_cannot_exceed_the_cap() -> None:
    world = await app_state_world()
    service = world.service(settings=app_state_settings(max_records_per_subject=3))
    token = await world.token()
    statuses: list[int] = []

    async def attempt() -> None:
        statuses.append((await service.create(token, basic(A_KEYS, PATIENT_A))).status)

    async with anyio.create_task_group() as group:
        for _ in range(20):
            group.start_soon(attempt)
    assert Counter(statuses) == {201: 3, 422: 17}


async def test_mounted_routes_accept_only_tokens_for_their_base() -> None:
    world = await app_state_world()
    service = world.service(settings=app_state_settings(url=None))
    for_r5 = await world.token(aud=R5)
    refused = await service.create(for_r5, basic(A_KEYS, f"{R5}/Patient/a"), bases=(R4,))
    assert refused.status == 401
    created = await service.create(for_r5, basic(A_KEYS, f"{R5}/Patient/a"), bases=(R5,))
    assert created.status == 201
    query = [("code", A_KEYS), ("subject", f"{R5}/Patient/a")]
    assert (await service.search(for_r5, query, bases=(R4,))).status == 401
    unserved = await service.search(for_r5, query, bases=("https://elsewhere.example.org/fhir",))
    assert unserved.status == 401
    # With its own address, App State accepts a token for any served base.
    own = world.service()
    assert (await own.search(for_r5, query, bases=(R4,))).status == 200


async def test_global_state_is_scoped_to_its_fhir_base() -> None:
    world = await app_state_world()
    service = world.service()
    on_r4 = await world.token(client_id="admin-app", patient=None, fhir_user=None, aud=R4)
    on_r5 = await world.token(client_id="admin-app", patient=None, fhir_user=None, aud=R5)
    created = await service.create(on_r4, basic(A_CONFIG))
    assert created.status == 201
    assert created.body is not None
    record_id = str(created.body["id"])
    query = [("code", A_CONFIG), ("subject:missing", "true")]
    found = await service.search(on_r5, query)
    assert found.body is not None
    assert found.body["total"] == 0
    update = basic(A_CONFIG, id=record_id)
    assert (await service.update(on_r5, record_id, update, 'W/"1"')).status == 412
    assert (await service.delete(on_r5, record_id, 'W/"1"')).status == 412
    # The cap is per base too.
    capped = world.service(settings=app_state_settings(max_global_records=1))
    assert (await capped.create(on_r5, basic(A_CONFIG))).status == 201
    assert (await capped.create(on_r5, basic(A_CONFIG))).status == 422
    found = await service.search(on_r4, query)
    assert found.body is not None
    assert found.body["total"] == 1
    assert (await service.delete(on_r4, record_id, 'W/"1"')).status == 204
