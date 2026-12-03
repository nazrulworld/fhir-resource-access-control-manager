"""Patient-context tokens only see their patient (US3; FR-011 to FR-014; research R6)."""

from __future__ import annotations

from typing import TYPE_CHECKING
from urllib.parse import parse_qsl

import httpx
import pytest

from fracm.guard import (
    Allow,
    EnforcementCapabilities,
    HttpRequest,
    PatientMembership,
    PolicyDecision,
    Refuse,
)
from fracm.guard.errors import ReasonCode
from tests.support.guard import GuardedApp, TokenFactory, guarded_app, token_factory

if TYPE_CHECKING:
    from fracm.guard import FhirRequest, ValidatedToken
    from fracm.guard.decision import Guard

pytestmark = pytest.mark.anyio
CAPS = EnforcementCapabilities(patient_membership=True, search_constraints=True)
BASE = "https://ehr.example.org"


async def decide(
    guard: Guard,
    token: str,
    method: str,
    path: str,
    query: str = "",
    *,
    capabilities: EnforcementCapabilities = CAPS,
    headers: dict[str, str] | None = None,
) -> Allow | Refuse:
    request = HttpRequest(
        method, path, query, {"authorization": f"Bearer {token}", **(headers or {})}, None
    )
    decision = await guard.decide(request, capabilities=capabilities)
    assert decision is not None
    return decision


def refused(decision: Allow | Refuse, reason: ReasonCode) -> None:
    assert isinstance(decision, Refuse), decision
    assert (decision.status, decision.reason) == (403, reason)


def params(decision: Allow | Refuse) -> list[tuple[str, str]]:
    assert isinstance(decision, Allow), decision
    assert decision.query is not None
    return parse_qsl(decision.query, keep_blank_values=True)


def required(decision: Allow | Refuse) -> tuple[object, ...]:
    assert isinstance(decision, Allow), decision
    assert decision.context is not None
    return decision.context.required


async def setup(scope: str = "patient/*.rs") -> tuple[Guard, str, TokenFactory]:
    f = await token_factory()
    return guarded_app(f).guard, await f.user(scope, patient="p1"), f


@pytest.mark.smart("SMART-GUARD-03")
async def test_patient_resource_is_the_context_patient_only() -> None:
    guard, token, _ = await setup()
    assert isinstance(await decide(guard, token, "GET", "/r4/Patient/p1"), Allow)
    assert required(await decide(guard, token, "GET", "/r4/Patient/p1")) == ()
    refused(await decide(guard, token, "GET", "/r4/Patient/p2"), ReasonCode.OTHER_PATIENT)
    refused(
        await decide(guard, token, "GET", "/r4/Patient/p2/_history/1"), ReasonCode.OTHER_PATIENT
    )
    assert params(await decide(guard, token, "GET", "/r4/Patient", "name=x")) == [
        ("name", "x"),
        ("_id", "p1"),
    ]
    unchanged = await decide(guard, token, "GET", "/r4/Patient", "_id=p1")
    assert isinstance(unchanged, Allow)
    assert unchanged.query is None
    refused(await decide(guard, token, "GET", "/r4/Patient", "_id=p1,p2"), ReasonCode.OTHER_PATIENT)
    refused(await decide(guard, token, "GET", "/r4/Patient/_history"), ReasonCode.OTHER_PATIENT)


@pytest.mark.smart("SMART-GUARD-03")
async def test_compartment_searches_are_narrowed() -> None:
    guard, token, _ = await setup()
    assert params(await decide(guard, token, "GET", "/r4/Observation", "code=x")) == [
        ("code", "x"),
        ("subject", "Patient/p1"),
    ]
    assert params(await decide(guard, token, "GET", "/r4/Encounter")) == [("patient", "p1")]
    for given in (
        "patient=p1",
        "subject=Patient/p1",
        f"subject={BASE}/r4/Patient/p1",
        "subject:Patient=p1",
        "performer=Patient/p1",
    ):
        decision = await decide(guard, token, "GET", "/r4/Observation", given)
        assert isinstance(decision, Allow), given
        assert decision.query is None, given
    for other in (
        "patient=p2",
        "subject=Patient/p2",
        "subject=p1,p2",
        "subject=https://other.example.org/Patient/p1",
    ):
        refused(
            await decide(guard, token, "GET", "/r4/Observation", other), ReasonCode.OTHER_PATIENT
        )
    assert isinstance(await decide(guard, token, "GET", "/r4/Patient/p1/Observation"), Allow)
    refused(
        await decide(guard, token, "GET", "/r4/Patient/p2/Observation"), ReasonCode.OTHER_PATIENT
    )


async def test_unprovable_searches_and_conditionals_are_refused() -> None:
    guard, token, _ = await setup("patient/*.cruds")
    for query in (
        "subject.name=x",
        "_has:Observation:patient:code=x",
        "subject:missing=true",
        "patient:not=p2",
    ):
        refused(
            await decide(guard, token, "GET", "/r4/Observation", query), ReasonCode.OTHER_PATIENT
        )
    refused(await decide(guard, token, "GET", "/r4/Observation/_history"), ReasonCode.OTHER_PATIENT)
    for method in ("PUT", "PATCH", "DELETE"):
        refused(
            await decide(guard, token, method, "/r4/Observation", "identifier=x"),
            ReasonCode.OTHER_PATIENT,
        )
    refused(
        await decide(
            guard, token, "POST", "/r4/Observation", headers={"if-none-exist": "identifier=x"}
        ),
        ReasonCode.OTHER_PATIENT,
    )


@pytest.mark.smart("SMART-GUARD-03")
async def test_by_id_requests_require_membership() -> None:
    guard, token, _ = await setup("patient/*.cruds")
    for method, path in (
        ("GET", "/r4/Observation/o1"),
        ("GET", "/r4/Observation/o1/_history/1"),
        ("GET", "/r4/Observation/o1/_history"),
        ("DELETE", "/r4/Observation/o1"),
    ):
        assert required(await decide(guard, token, method, path)) == (
            PatientMembership("p1", "Observation"),
        )
    refused(
        await decide(
            guard, token, "GET", "/r4/Observation/o1", capabilities=EnforcementCapabilities()
        ),
        ReasonCode.UNSUPPORTED_CONSTRAINT,
    )


async def test_no_patient_in_context_is_refused() -> None:
    f = await token_factory()
    guard = guarded_app(f).guard
    token = await f.user("patient/*.rs")
    for path in ("/r4/Patient/p1", "/r4/Observation", "/r4/Observation/o1", "/r4/Medication/med1"):
        refused(await decide(guard, token, "GET", path), ReasonCode.NO_PATIENT_CONTEXT)


class SharedPolicy:
    async def decide(self, request: FhirRequest, token: ValidatedToken) -> PolicyDecision:
        del token
        return PolicyDecision(allowed=request.resource_type != "Practitioner")


async def test_shared_types_need_an_explicit_scope() -> None:
    f = await token_factory()
    guard = guarded_app(f).guard
    explicit = await f.user(
        "patient/Observation.rs patient/Medication.rs patient/Practitioner.rs", patient="p1"
    )
    wildcard = await f.user("patient/*.cruds", patient="p1")
    read = await decide(guard, explicit, "GET", "/r4/Medication/med1")
    assert required(read) == ()
    search = await decide(guard, explicit, "GET", "/r4/Medication", "code=x")
    assert isinstance(search, Allow)
    assert search.query is None
    for decision in (
        await decide(guard, wildcard, "GET", "/r4/Medication/med1"),
        await decide(guard, wildcard, "GET", "/r4/Medication"),
    ):
        assert isinstance(decision, Refuse)
        assert decision.reason is ReasonCode.INSUFFICIENT_SCOPE
        assert decision.challenge is not None
        assert 'scope="patient/Medication.' in decision.challenge
    writer = await f.user("patient/Medication.cruds", patient="p1")
    for method in ("POST", "PUT", "DELETE"):
        path = "/r4/Medication" if method == "POST" else "/r4/Medication/med1"
        refused(await decide(guard, writer, method, path), ReasonCode.OTHER_PATIENT)
    restricted = guarded_app(f, shared_resource_policy=SharedPolicy()).guard
    assert isinstance(await decide(restricted, explicit, "GET", "/r4/Medication/med1"), Allow)
    refused(await decide(restricted, explicit, "GET", "/r4/Practitioner/dr"), ReasonCode.POLICY)


async def test_includes() -> None:
    guard, token, f = await setup()
    refused(
        await decide(guard, token, "GET", "/r4/Observation", "_include=Observation:performer"),
        ReasonCode.OTHER_PATIENT,
    )
    refused(
        await decide(
            guard, token, "GET", "/r4/Observation", "_include=Observation:performer:Practitioner"
        ),
        ReasonCode.INSUFFICIENT_SCOPE,
    )
    refused(
        await decide(
            guard, token, "GET", "/r4/Observation", "_include:iterate=Observation:subject:Patient"
        ),
        ReasonCode.OTHER_PATIENT,
    )
    refused(
        await decide(guard, token, "GET", "/r4/Observation", "_include=*"), ReasonCode.OTHER_PATIENT
    )
    allowed = await decide(
        guard, token, "GET", "/r4/Observation", "_include=Observation:subject:Patient"
    )
    assert PatientMembership("p1", "Patient") in required(allowed)
    rev = await decide(guard, token, "GET", "/r4/Patient", "_revinclude=Encounter:patient")
    assert PatientMembership("p1", "Encounter") in required(rev)
    shared = await f.user("patient/Observation.rs patient/Practitioner.rs", patient="p1")
    with_dr = await decide(
        guard, shared, "GET", "/r4/Observation", "_include=Observation:performer:Practitioner"
    )
    assert isinstance(with_dr, Allow)
    assert all(getattr(c, "resource_type", None) != "Practitioner" for c in required(with_dr))
    backend = await f.backend("system/*.rs")
    assert isinstance(
        await decide(guard, backend, "GET", "/r4/Observation", "_include=Observation:performer"),
        Allow,
    )
    narrow = await f.backend("system/Observation.rs")
    assert isinstance(
        await decide(guard, narrow, "GET", "/r4/Observation", "_include=Observation:performer"),
        Refuse,
    )


async def http_ids(app: GuardedApp, token: str, path: str, **params: str) -> list[str]:
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url=BASE) as http:
        response = await http.get(path, params=params, headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200, response.text
    return sorted(e["resource"]["id"] for e in response.json().get("entry", []))


@pytest.mark.smart("SMART-GUARD-03")
async def test_patient_isolation_through_the_reference_server() -> None:
    f = await token_factory()
    app = guarded_app(f)
    token = await f.user("patient/*.rs", patient="p1")
    assert await http_ids(app, token, "/r4/Observation") == ["o1", "o2"]
    assert await http_ids(app, token, "/r4/Patient") == ["p1"]
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url=BASE) as http:
        auth = {"Authorization": f"Bearer {token}"}
        foreign = await http.get("/r4/Observation/o3", headers=auth)
        missing = await http.get("/r4/Observation/nope", headers=auth)
        posted = await http.post(
            "/r4/Observation/_search", data={"category": "laboratory"}, headers=auth
        )
    assert foreign.status_code == missing.status_code == 404
    assert foreign.content == missing.content
    assert sorted(e["resource"]["id"] for e in posted.json()["entry"]) == ["o1"]


async def test_explicit_shared_scopes_survive_a_patient_wildcard_at_issuance() -> None:
    """An explicit shared-type scope survives a patient wildcard at issuance.

    ``patient/*.rs patient/Medication.rs`` keeps both scopes, so the guard reads Medication
    while the wildcard still does not reach other shared types.
    """
    f = await token_factory()
    token = await f.user("patient/*.rs patient/Medication.rs", patient="p1")
    guard = guarded_app(f).guard
    assert isinstance(await decide(guard, token, "GET", "/r4/Medication/med1"), Allow)
    practitioner = await decide(guard, token, "GET", "/r4/Practitioner/dr")
    assert isinstance(practitioner, Refuse)
    assert practitioner.reason is ReasonCode.INSUFFICIENT_SCOPE
    assert isinstance(await decide(guard, token, "GET", "/r4/Observation/o1"), Allow)


async def test_include_targets_in_system_context() -> None:
    f = await token_factory()
    guard = guarded_app(f).guard
    narrow = await f.backend("system/Observation.rs")
    denied = await decide(
        guard, narrow, "GET", "/r4/Observation", "_include=Observation:subject:Patient"
    )
    assert isinstance(denied, Refuse)
    assert denied.reason is ReasonCode.INSUFFICIENT_SCOPE
    granular = await f.backend("system/Observation.rs system/Practitioner.rs?active=true")
    allowed = await decide(
        guard, granular, "GET", "/r4/Observation", "_include=Observation:performer:Practitioner"
    )
    [constraint] = required(allowed)
    assert getattr(constraint, "resource_type", None) == "Practitioner"
    lab_token = await f.backend("system/Observation.rs?category=laboratory")
    [lab] = required(await decide(guard, lab_token, "GET", "/r4/Observation/o1"))
    assert getattr(lab, "resource_type", None) == "Observation"
