"""Conformance checks for the App State statements (feature 006, experimental).

Behavioural tests in ``tests/unit/appstate``, ``tests/e2e`` and the matrix below carry the
statement ids.
"""

from __future__ import annotations

import tomllib
from pathlib import Path

CATALOGUE = Path(__file__).parent / "app_state.toml"


def test_catalogue_is_well_formed() -> None:
    data = tomllib.loads(CATALOGUE.read_text(encoding="utf-8"))
    assert data["feature"] == "006-app-state"
    ids = [s["id"] for s in data["statement"]]
    assert len(ids) == len(set(ids))
    assert all(s["level"] in {"SHALL", "SHOULD", "MUST", "MAY"} for s in data["statement"])
    assert all(s["text"] and s["section"] for s in data["statement"])


# --- isolation matrix (US2, T018, SC-001, FR-012-FR-015) -----------------------------------

import itertools  # noqa: E402
import json  # noqa: E402
from typing import TYPE_CHECKING  # noqa: E402

import pytest  # noqa: E402

from tests.support.app_state import (  # noqa: E402
    A_CONFIG,
    A_KEYS,
    B_KEYS,
    DOCTOR,
    PATIENT_A,
    PATIENT_C,
    AppStateWorld,
    app_state_world,
)
from tests.support.clients import R4  # noqa: E402

if TYPE_CHECKING:
    from fracm.appstate import AppStateResult, AppStateService

OTHER_DOCTOR = f"{R4}/Practitioner/zz"
SUBJECTS = {
    "patient": PATIENT_A,
    "other-patient": PATIENT_C,
    "user": DOCTOR,
    "other-user": OTHER_DOCTOR,
    "global": None,
}
CODES = {"a-keys": A_KEYS, "b-keys": B_KEYS, "a-config": A_CONFIG}
SCOPES = {
    "full": "launch/patient patient/Basic.cruds user/Basic.cruds fhirUser",
    "none": "launch/patient fhirUser",
    "narrow": f"launch/patient fhirUser patient/Basic.s?code={A_KEYS}",
}
CLIENTS = ("app-a", "app-b", "admin-app")
# (client, code, subject) combinations reachable by trust and context
REACHABLE = {
    ("app-a", "a-keys", "patient"),
    ("app-a", "a-keys", "user"),
    ("app-a", "a-config", "patient"),
    ("app-a", "a-config", "user"),
    ("app-b", "b-keys", "patient"),
    ("app-b", "b-keys", "user"),
    ("admin-app", "a-config", "global"),
}


def _body(code: str, subject: str | None, record_id: str | None = None) -> bytes:
    system, _, value = code.partition("|")
    resource: dict[str, object] = {
        "resourceType": "Basic",
        "code": {"coding": [{"system": system, "code": value}]},
    }
    if subject is not None:
        resource["subject"] = {"reference": subject}
    if record_id is not None:
        resource["id"] = record_id
    return json.dumps(resource).encode()


def _scope_allows(scope: str, subject: str, code: str, letter: str) -> bool:
    if scope == "none":
        return False
    if scope == "narrow":
        return letter == "s" and subject == "patient" and code == "a-keys"
    return True


async def _seeded(world: AppStateWorld) -> dict[tuple[str, str], str]:
    """Seed one record per (code, subject) through the trusted owner; return their ids."""
    owner = {"a-keys": "app-a", "b-keys": "app-b", "a-config": "app-a"}
    service = world.service()
    ids: dict[tuple[str, str], str] = {}
    for code_name, subject_name in itertools.product(CODES, ["patient", "user"]):
        token = await world.token(SCOPES["full"], client_id=owner[code_name])
        created = await service.create(token, _body(CODES[code_name], SUBJECTS[subject_name]))
        assert created.status == 201, (code_name, subject_name, created.body)
        assert created.body is not None
        ids[code_name, subject_name] = str(created.body["id"])
    admin = await world.token(SCOPES["full"], client_id="admin-app", patient=None, fhir_user=None)
    created = await service.create(admin, _body(A_CONFIG, None))
    assert created.body is not None
    ids["a-config", "global"] = str(created.body["id"])
    return ids


async def _search(
    service: AppStateService, token: str, code: str, subject: str | None
) -> AppStateResult:
    query = [("code", code), ("subject", subject) if subject else ("subject:missing", "true")]
    return await service.search(token, query)


@pytest.mark.anyio
@pytest.mark.smart("SMART-APPSTATE-14")
@pytest.mark.smart("SMART-APPSTATE-15")
async def test_search_and_create_matrix() -> None:
    """Allowed exactly when context, trust and scope agree; 403 bodies never depend on data."""
    empty, seeded = await app_state_world(), await app_state_world()
    await _seeded(seeded)
    checked = 0
    for client, scope, code_name, subject_name in itertools.product(
        CLIENTS, SCOPES, CODES, SUBJECTS
    ):
        is_admin = client == "admin-app"
        subject = SUBJECTS[subject_name]
        results: list[AppStateResult] = []
        for world in (empty, seeded):
            token = await world.token(
                SCOPES[scope],
                client_id=client,
                patient=None if is_admin else "a",
                fhir_user=None if is_admin else "Practitioner/b",
            )
            results.append(await _search(world.service(), token, CODES[code_name], subject))
        reachable = (client, code_name, subject_name) in REACHABLE
        context_subject = "user" if subject_name == "global" else subject_name
        allowed = reachable and _scope_allows(scope, context_subject, code_name, "s")
        for result in results:
            assert (result.status == 200) is allowed, (client, scope, code_name, subject_name)
            if not allowed:
                assert result.status == 403
        if not allowed:
            assert results[0].body == results[1].body  # existence never leaks
            assert results[0].headers == results[1].headers
        checked += 1
    assert checked == len(CLIENTS) * len(SCOPES) * len(CODES) * len(SUBJECTS)


@pytest.mark.anyio
@pytest.mark.smart("SMART-APPSTATE-14")
async def test_update_and_delete_of_unreachable_records_look_missing() -> None:
    world = await app_state_world()
    ids = await _seeded(world)
    service = world.service()
    intruder = await world.token(SCOPES["full"], client_id="app-b")
    record_id = ids["a-keys", "patient"]
    # the body names reachable state (b's own code), the stored record is a's: 412, unchanged
    disguised = _body(B_KEYS, PATIENT_A, record_id)
    assert (await service.update(intruder, record_id, disguised, 'W/"1"')).status == 412
    assert (await service.delete(intruder, record_id, 'W/"1"')).status == 412
    missing = await service.delete(intruder, "doesnotexist", 'W/"1"')
    unreachable = await service.delete(intruder, record_id, 'W/"1"')
    assert (missing.status, missing.body) == (unreachable.status, unreachable.body)
    owner = await world.token(SCOPES["full"], client_id="app-a")
    found = await service.search(owner, [("code", A_KEYS), ("subject", PATIENT_A)])
    assert found.body is not None
    assert found.body["total"] == 1
    # the body names unreachable state: 403 from the request alone
    foreign = _body(A_KEYS, PATIENT_A, record_id)
    assert (await service.update(intruder, record_id, foreign, 'W/"1"')).status == 403


@pytest.mark.anyio
async def test_insufficient_scope_names_a_permitting_scope() -> None:
    world = await app_state_world()
    service = world.service()
    narrow = await world.token(SCOPES["narrow"])
    refused = await service.create(narrow, _body(A_KEYS, PATIENT_A))
    assert refused.status == 403
    assert refused.headers["WWW-Authenticate"] == (
        'Bearer realm="appstate", error="insufficient_scope", '
        f'scope="patient/Basic.c?code={A_KEYS}"'
    )
    ids = await _seeded(world)
    no_delete = await world.token("launch/patient fhirUser patient/Basic.crus")
    result = await service.delete(no_delete, ids["a-keys", "patient"], 'W/"1"')
    assert result.status == 403
    assert "patient/Basic.d?code=" in result.headers["WWW-Authenticate"]


@pytest.mark.anyio
async def test_patient_state_needs_a_patient_in_context() -> None:
    world = await app_state_world()
    token = await world.token(SCOPES["full"], patient=None)
    result = await world.service().create(token, _body(A_KEYS, PATIENT_A))
    assert result.status == 403
