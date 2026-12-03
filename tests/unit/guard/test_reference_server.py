"""The conformance kit's reference FHIR server applies required constraints (FR-013, FR-022)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, cast

import httpx
import pytest

from fracm.guard.context import SCOPE_KEY, AccessContext, PatientMembership, SearchConstraint
from fracm.guard.request import parse_fhir_request
from fracm.guard.testing import ReferenceFhirServer
from fracm.scopes import Constraint, parse_scopes
from tests.support.guard import endpoint

if TYPE_CHECKING:
    from fracm.guard.context import RequiredConstraint
    from fracm.guard.types import Receive, Scope, Send

pytestmark = pytest.mark.anyio
BASE = "https://ehr.example.org"

LAB = {
    "coding": [
        {
            "system": "http://terminology.hl7.org/CodeSystem/observation-category",
            "code": "laboratory",
        }
    ]
}
VITALS = {"coding": [{"code": "vital-signs"}]}
RESOURCES: list[dict[str, Any]] = [
    {"resourceType": "Patient", "id": "p1"},
    {"resourceType": "Patient", "id": "p2"},
    {"resourceType": "Practitioner", "id": "dr"},
    {
        "resourceType": "Observation",
        "id": "o1",
        "subject": {"reference": "Patient/p1"},
        "category": [LAB],
        "performer": [{"reference": "Practitioner/dr"}],
    },
    {
        "resourceType": "Observation",
        "id": "o2",
        "subject": {"reference": "Patient/p1"},
        "category": [VITALS],
    },
    {
        "resourceType": "Observation",
        "id": "o3",
        "subject": {"reference": "Patient/p2"},
        "category": [LAB],
    },
]
MEMBER = PatientMembership("p1", "Observation")
LAB_ONLY = SearchConstraint("Observation", (frozenset({Constraint("category", "laboratory")}),))


def server() -> ReferenceFhirServer:
    s = ReferenceFhirServer(endpoint=endpoint())
    s.seed(RESOURCES)
    return s


class Harness:
    """Injects an access context into the ASGI scope, as the guard would."""

    def __init__(self, app: ReferenceFhirServer) -> None:
        self.app = app
        self.required: tuple[RequiredConstraint, ...] = ()
        self.last: AccessContext | None = None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            path, query = str(scope["path"]), cast("bytes", scope["query_string"]).decode()
            self.last = AccessContext(
                client_id="app",
                subject="alice",
                fhir_user=None,
                patient="p1",
                encounter=None,
                fhir_context=(),
                scopes=parse_scopes("patient/*.cruds"),
                expires_at=datetime(2026, 12, 3, tzinfo=UTC),
                request=parse_fhir_request("OPTIONS", path, query, endpoint=endpoint()),
                required=self.required,
            )
            scope = {**scope, SCOPE_KEY: self.last}
        await self.app(scope, receive, send)

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.ASGITransport(self), base_url=BASE)


def ids(response: httpx.Response) -> list[str]:
    bundle = response.json()
    assert bundle["resourceType"] == "Bundle"
    return sorted(e["resource"]["id"] for e in bundle.get("entry", []))


async def test_unconstrained_reads_and_searches() -> None:
    h = Harness(server())
    async with h.client() as http:
        assert (await http.get("/r4/Observation/o3")).json()["id"] == "o3"
        assert ids(await http.get("/r4/Observation")) == ["o1", "o2", "o3"]
        assert ids(await http.get("/r4/Observation", params={"subject": "Patient/p1"})) == [
            "o1",
            "o2",
        ]
        assert ids(await http.get("/r4/Observation", params={"patient": "p1"})) == ["o1", "o2"]
        assert ids(await http.get("/r4/Observation", params={"category": "laboratory"})) == [
            "o1",
            "o3",
        ]
        system_code = "http://terminology.hl7.org/CodeSystem/observation-category|laboratory"
        assert ids(await http.get("/r4/Observation", params={"category": system_code})) == [
            "o1",
            "o3",
        ]
        assert ids(await http.get("/r4/Observation", params={"category": "x|laboratory"})) == []
        assert ids(
            await http.get("/r4/Observation", params={"category": "laboratory,vital-signs"})
        ) == ["o1", "o2", "o3"]
        assert ids(await http.get("/r4/Patient", params={"_id": "p2"})) == ["p2"]
        assert ids(await http.get("/r4/Patient/p1/Observation")) == ["o1", "o2"]
        assert (await http.get("/r4/Observation", params={"category:not": "x"})).status_code == 400
        assert (await http.get("/r4/metadata")).json()["resourceType"] == "CapabilityStatement"


async def test_membership_on_by_id_requests_looks_like_missing() -> None:
    h = Harness(server())
    h.required = (MEMBER,)
    async with h.client() as http:
        assert (await http.get("/r4/Observation/o1")).status_code == 200
        foreign = await http.get("/r4/Observation/o3")
        missing = await http.get("/r4/Observation/nope")
        assert foreign.status_code == missing.status_code == 404
        assert foreign.content == missing.content
        assert (await http.delete("/r4/Observation/o3")).status_code == 404
        assert (await http.get("/r4/Observation/o3/_history/1")).status_code == 404
        assert (await http.get("/r4/Observation/o1/_history/1")).status_code == 200
        assert (await http.get("/r4/Observation/o1/_history/9")).status_code == 404
        assert ids(await http.get("/r4/Observation/o1/_history")) == ["o1"]
        assert ids(await http.get("/r4/Observation")) == ["o1", "o2"]
    assert h.last is not None
    assert h.last.unacknowledged == ()


async def test_search_constraint_filters_and_includes() -> None:
    h = Harness(server())
    h.required = (MEMBER, LAB_ONLY, PatientMembership("p1", "Practitioner"))
    async with h.client() as http:
        assert ids(await http.get("/r4/Observation")) == ["o1"]
        assert (await http.get("/r4/Observation/o2")).status_code == 404
        included = await http.get("/r4/Observation", params={"_include": "Observation:performer"})
        assert ids(included) == ["o1"]
    unconstrained = Harness(server())
    unconstrained.required = (MEMBER,)
    async with unconstrained.client() as http:
        with_dr = await http.get("/r4/Observation", params={"_include": "Observation:performer"})
        assert ids(with_dr) == ["dr", "o1", "o2"]


async def test_writes_respect_constraints() -> None:
    h = Harness(server())
    h.required = (MEMBER,)
    obs = {"resourceType": "Observation", "subject": {"reference": "Patient/p1"}}
    foreign = {"resourceType": "Observation", "subject": {"reference": "Patient/p2"}}
    async with h.client() as http:
        created = await http.post("/r4/Observation", content=json.dumps(obs))
        assert created.status_code == 201
        new_id = created.json()["id"]
        assert (await http.post("/r4/Observation", content=json.dumps(foreign))).status_code == 403
        update = {**obs, "id": new_id, "status": "final"}
        assert (
            await http.put(f"/r4/Observation/{new_id}", content=json.dumps(update))
        ).status_code == 200
        moved = {**foreign, "id": new_id}
        assert (
            await http.put(f"/r4/Observation/{new_id}", content=json.dumps(moved))
        ).status_code == 403
        assert (
            await http.put("/r4/Observation/o3", content=json.dumps({**foreign, "id": "o3"}))
        ).status_code == 404
        patch = [{"op": "replace", "path": "/subject/reference", "value": "Patient/p2"}]
        patched = await http.patch(f"/r4/Observation/{new_id}", content=json.dumps(patch))
        assert patched.status_code == 403
        ok_patch = [{"op": "add", "path": "/status", "value": "amended"}]
        assert (await http.patch(f"/r4/Observation/{new_id}", content=json.dumps(ok_patch))).json()[
            "status"
        ] == "amended"
        assert (await http.delete(f"/r4/Observation/{new_id}")).status_code == 204
        assert (await http.get(f"/r4/Observation/{new_id}")).status_code == 404


async def test_bad_requests() -> None:
    h = Harness(server())
    async with h.client() as http:
        assert (await http.post("/r4/Observation", content=b"not json")).status_code == 400
        assert (await http.post("/r4/Observation", content=b"[1]")).status_code == 400
        assert (
            await http.post("/r4/Observation", content=b'{"resourceType": "Patient"}')
        ).status_code == 400
        bad_patch = [{"op": "move", "from": "/a", "path": "/b"}]
        assert (
            await http.patch("/r4/Observation/o1", content=json.dumps(bad_patch))
        ).status_code == 400
        assert (await http.get("/r4/NotAType")).status_code == 400
        assert (await http.post("/r4/$export")).status_code == 400


async def test_without_guard_context_serves_everything() -> None:
    async with httpx.AsyncClient(transport=httpx.ASGITransport(server()), base_url=BASE) as http:
        assert ids(await http.get("/r4/Observation")) == ["o1", "o2", "o3"]


async def test_more_matching_rules_and_patient_membership() -> None:
    s = server()
    s.seed(
        [
            {
                "resourceType": "Observation",
                "id": "o4",
                "subject": {"reference": "Patient/p1"},
                "status": "final",
                "valueInteger": 3,
            }
        ]
    )
    h = Harness(s)
    async with h.client() as http:
        assert ids(await http.get("/r4/Observation", params={"status": "final"})) == ["o4"]
        assert ids(await http.get("/r4/Observation", params={"value-integer": "3"})) == []
        assert ids(await http.get("/r4/Observation", params={"valueInteger": "3"})) == []
    h.required = (PatientMembership("p1", "Patient"),)
    async with h.client() as http:
        assert (await http.get("/r4/Patient/p1")).status_code == 200
        assert (await http.get("/r4/Patient/p2")).status_code == 404


async def test_patch_edge_cases_and_lifespan() -> None:
    h = Harness(server())
    async with h.client() as http:
        assert (await http.patch("/r4/Observation/o1", content=b"{")).status_code == 400
        deep = [{"op": "add", "path": "/nope/deeper/x", "value": 1}]
        assert (await http.patch("/r4/Observation/o1", content=json.dumps(deep))).status_code == 400
        removed = await http.patch(
            "/r4/Observation/o1", content=json.dumps([{"op": "remove", "path": "/performer"}])
        )
        assert "performer" not in removed.json()
    sent: list[object] = []

    async def receive() -> dict[str, object]:
        return {"type": "lifespan.startup"}

    async def send(message: dict[str, object]) -> None:
        sent.append(message)

    await server()({"type": "lifespan"}, receive, send)  # type: ignore[arg-type]
    assert sent == []
