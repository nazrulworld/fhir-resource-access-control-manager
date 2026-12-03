"""Writes under patient/ scopes are checked against the context patient (FR-013a; research R8)."""

from __future__ import annotations

import json

import httpx
import pytest

from fracm.guard import Allow, EnforcementCapabilities, HttpRequest, PatientMembership, Refuse
from fracm.guard.errors import ReasonCode
from tests.support.guard import guard_settings, guarded_app, token_factory

pytestmark = pytest.mark.anyio
CAPS = EnforcementCapabilities(patient_membership=True, search_constraints=True)
BASE = "https://ehr.example.org"
R4 = f"{BASE}/r4"
JSON = "application/fhir+json"


def obs(*refs: str, **extra: object) -> bytes:
    body: dict[str, object] = {"resourceType": "Observation", "status": "final"}
    if refs:
        body["subject"] = {"reference": refs[0]}
        body["focus"] = [{"reference": r} for r in refs[1:]]
    body.update(extra)
    return json.dumps(body).encode()


async def write(
    method: str,
    path: str,
    body: bytes,
    content_type: str = JSON,
    *,
    capabilities: EnforcementCapabilities = CAPS,
    scope: str = "patient/*.cruds",
) -> Allow | Refuse:
    f = await token_factory()
    token = await f.user(scope, patient="p1")
    headers = {"authorization": f"Bearer {token}", "content-type": content_type}
    decision = await guarded_app(f).guard.decide(
        HttpRequest(method, path, "", headers, body), capabilities=capabilities
    )
    assert decision is not None
    return decision


def refused(decision: Allow | Refuse) -> None:
    assert isinstance(decision, Refuse), decision
    assert (decision.status, decision.reason) == (403, ReasonCode.OTHER_PATIENT)


def allowed(decision: Allow | Refuse) -> tuple[object, ...]:
    assert isinstance(decision, Allow), decision
    assert decision.context is not None
    return decision.context.required


@pytest.mark.smart("SMART-GUARD-03")
async def test_create_must_reference_the_context_patient_only() -> None:
    assert allowed(await write("POST", "/r4/Observation", obs("Patient/p1"))) == ()
    assert (
        allowed(await write("POST", "/r4/Observation", obs(f"{R4}/Patient/p1", "Practitioner/dr")))
        == ()
    )
    for body in (
        obs("Patient/p2"),
        obs("Patient/p1", "Patient/p2"),
        obs(f"{R4}/Patient/p2"),
        obs("https://other.example.org/fhir/Patient/p1"),
        obs("Practitioner/dr"),
        obs(),
        obs("Patient/p1", contained=[{"resourceType": "Patient", "id": "x"}]),
        obs("Patient/p1", note=[{"authorReference": {"reference": "Patient/p2"}}]),
    ):
        refused(await write("POST", "/r4/Observation", body))


async def test_update_and_patient_resource() -> None:
    assert allowed(await write("PUT", "/r4/Observation/o1", obs("Patient/p1"))) == (
        PatientMembership("p1", "Observation"),
    )
    refused(await write("PUT", "/r4/Observation/o1", obs("Patient/p2")))
    patient = json.dumps({"resourceType": "Patient", "id": "p1", "active": True}).encode()
    assert allowed(await write("PUT", "/r4/Patient/p1", patient)) == ()
    refused(
        await write(
            "PUT", "/r4/Patient/p2", json.dumps({"resourceType": "Patient", "id": "p2"}).encode()
        )
    )
    refused(
        await write(
            "PUT", "/r4/Patient/p1", json.dumps({"resourceType": "Patient", "id": "p2"}).encode()
        )
    )
    refused(await write("POST", "/r4/Patient", json.dumps({"resourceType": "Patient"}).encode()))


@pytest.mark.parametrize(
    "body",
    [
        b"not json",
        b"[1]",
        json.dumps({"resourceType": "Condition", "subject": {"reference": "Patient/p1"}}).encode(),
    ],
)
async def test_unparsable_or_mismatched_bodies_are_invalid(body: bytes) -> None:
    decision = await write("POST", "/r4/Observation", body)
    assert isinstance(decision, Refuse)
    assert (decision.status, decision.reason) == (400, ReasonCode.MALFORMED)


async def test_json_patch() -> None:
    patch = "application/json-patch+json"

    def ops(*operations: dict[str, object]) -> bytes:
        return json.dumps(list(operations)).encode()

    member = (PatientMembership("p1", "Observation"),)
    ok = ops({"op": "replace", "path": "/status", "value": "amended"})
    assert allowed(await write("PATCH", "/r4/Observation/o1", ok, patch)) == member
    own = ops({"op": "replace", "path": "/subject/reference", "value": "Patient/p1"})
    assert allowed(await write("PATCH", "/r4/Observation/o1", own, patch)) == member
    for bad in (
        ops({"op": "replace", "path": "/subject/reference", "value": "Patient/p2"}),
        ops({"op": "add", "path": "/focus/-", "value": {"reference": "Patient/p2"}}),
    ):
        refused(await write("PATCH", "/r4/Observation/o1", bad, patch))
    undecidable = ops({"op": "move", "from": "/a", "path": "/subject"})
    assert allowed(await write("PATCH", "/r4/Observation/o1", undecidable, patch)) == member
    fhirpath = json.dumps({"resourceType": "Parameters", "parameter": []}).encode()
    assert allowed(await write("PATCH", "/r4/Observation/o1", fhirpath)) == member
    invalid = await write("PATCH", "/r4/Observation/o1", b'{"op": 1}', patch)
    assert isinstance(invalid, Refuse)
    assert invalid.status == 400


async def test_xml_bodies_need_membership_support() -> None:
    xml = b"<Observation xmlns='http://hl7.org/fhir'/>"
    assert allowed(await write("POST", "/r4/Observation", xml, "application/fhir+xml")) == (
        PatientMembership("p1", "Observation"),
    )
    unsupported = await write(
        "POST",
        "/r4/Observation",
        xml,
        "application/fhir+xml",
        capabilities=EnforcementCapabilities(),
    )
    assert isinstance(unsupported, Refuse)
    assert unsupported.reason is ReasonCode.UNSUPPORTED_CONSTRAINT


async def test_system_writes_are_not_scanned() -> None:
    f = await token_factory()
    token = await f.backend("system/*.cruds")
    decision = await guarded_app(f).guard.decide(
        HttpRequest(
            "POST", "/r4/Observation", "", {"authorization": f"Bearer {token}"}, obs("Patient/p2")
        ),
        capabilities=CAPS,
    )
    assert isinstance(decision, Allow)


async def test_bodies_reach_the_server_unchanged() -> None:
    f = await token_factory()
    app = guarded_app(f, settings=guard_settings(max_body_bytes=4096))
    token = await f.user("patient/*.cruds", patient="p1")
    body = obs("Patient/p1") + b"  "
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url=BASE) as http:
        response = await http.post(
            "/r4/Observation",
            content=body,
            headers={"Authorization": f"Bearer {token}", "Content-Type": JSON},
        )
    assert response.status_code == 201, response.text
    assert app.bodies[id(app.received[-1])] == body
