"""Granular scopes narrow searches (US4; FR-015, FR-016; research R7)."""

from __future__ import annotations

from urllib.parse import parse_qsl

import httpx
import pytest

from fracm.guard import Allow, EnforcementCapabilities, HttpRequest, Refuse, SearchConstraint
from fracm.guard.errors import ReasonCode
from fracm.guard.narrowing import CannotProve, OutsideGrant, narrow_granular
from fracm.scopes import Constraint
from tests.support.guard import LAB_CODE, guarded_app, token_factory

pytestmark = pytest.mark.anyio
CAPS = EnforcementCapabilities(patient_membership=True, search_constraints=True)
LAB = (frozenset({Constraint("category", "laboratory")}),)
TWO = (
    frozenset({Constraint("category", "laboratory")}),
    frozenset({Constraint("category", "vital-signs")}),
)


def narrowed(
    params: list[tuple[str, str]], alternatives: tuple[frozenset[Constraint], ...]
) -> list[tuple[str, str]]:
    return list(narrow_granular(tuple(params), alternatives))


@pytest.mark.smart("SMART-GUARD-04")
def test_single_parameter_grants() -> None:
    assert narrowed([("code", "x")], LAB) == [("code", "x"), ("category", "laboratory")]
    assert narrowed([("category", "laboratory")], LAB) == [("category", "laboratory")]
    assert narrowed([("category", "laboratory,vital-signs")], LAB) == [("category", "laboratory")]
    assert narrowed([], TWO) == [("category", "laboratory,vital-signs")]
    assert narrowed([("category", "vital-signs,exam")], TWO) == [("category", "vital-signs")]
    with pytest.raises(OutsideGrant):
        narrowed([("category", "vital-signs")], LAB)
    with pytest.raises(OutsideGrant):
        narrowed([("category", "laboratory"), ("category", "exam")], LAB)


def test_several_parameters_in_one_grant() -> None:
    both = (frozenset({Constraint("category", "laboratory"), Constraint("status", "final")}),)
    assert narrowed([], both) == [("category", "laboratory"), ("status", "final")]
    assert narrowed([("status", "final,amended")], both) == [
        ("status", "final"),
        ("category", "laboratory"),
    ]
    with pytest.raises(OutsideGrant):
        narrowed([("status", "amended")], both)


def test_token_system_matching() -> None:
    sys_lab = f"{LAB_CODE}|laboratory"
    with_system = (frozenset({Constraint("category", sys_lab)}),)
    assert narrowed([("category", "laboratory")], with_system) == [("category", sys_lab)]
    assert narrowed([("category", sys_lab)], with_system) == [("category", sys_lab)]
    with pytest.raises(OutsideGrant):
        narrowed([("category", "http://other|laboratory")], with_system)
    assert narrowed([("category", sys_lab)], LAB) == [("category", sys_lab)]
    with pytest.raises(OutsideGrant):
        narrowed([("category", "|laboratory")], with_system)


def test_inexpressible_grants() -> None:
    different = (
        frozenset({Constraint("category", "laboratory")}),
        frozenset({Constraint("code", "x")}),
    )
    repeated = (frozenset({Constraint("code", "a"), Constraint("code", "b")}),)
    mixed = (
        frozenset({Constraint("category", "laboratory")}),
        frozenset({Constraint("category", "exam"), Constraint("status", "final")}),
    )
    for alternatives in (different, repeated, mixed):
        with pytest.raises(CannotProve):
            narrowed([], alternatives)
    for modifier in ("category:not", "category:missing", "category:above", "category:text"):
        with pytest.raises(CannotProve):
            narrowed([(modifier, "x")], LAB)


async def test_searches_through_the_guard() -> None:
    f = await token_factory()
    guard = guarded_app(f).guard
    token = await f.user("patient/Observation.rs?category=laboratory", patient="p1")
    auth = {"authorization": f"Bearer {token}"}

    async def decide(query: str, caps: EnforcementCapabilities = CAPS) -> Allow | Refuse:
        decision = await guard.decide(
            HttpRequest("GET", "/r4/Observation", query, auth), capabilities=caps
        )
        assert decision is not None
        return decision

    allowed = await decide("code=x")
    assert isinstance(allowed, Allow)
    assert allowed.query is not None
    assert parse_qsl(allowed.query) == [
        ("code", "x"),
        ("subject", "Patient/p1"),
        ("category", "laboratory"),
    ]
    assert allowed.context is not None
    assert not [c for c in allowed.context.required if isinstance(c, SearchConstraint)]
    outside = await decide("category=vital-signs")
    assert isinstance(outside, Refuse)
    assert outside.reason is ReasonCode.INSUFFICIENT_SCOPE
    assert outside.status == 403
    modified = await decide("category:not=exam")
    assert isinstance(modified, Allow)
    assert modified.context is not None
    assert any(isinstance(c, SearchConstraint) for c in modified.context.required)
    unsupported = await decide(
        "category:not=exam", EnforcementCapabilities(patient_membership=True)
    )
    assert isinstance(unsupported, Refuse)
    assert unsupported.reason is ReasonCode.UNSUPPORTED_CONSTRAINT


async def test_backend_granular_search_is_narrowed() -> None:
    f = await token_factory()
    token = await f.backend("system/Observation.rs?category=laboratory")
    decision = await guarded_app(f).guard.decide(
        HttpRequest("GET", "/r4/Observation", "", {"authorization": f"Bearer {token}"}),
        capabilities=CAPS,
    )
    assert isinstance(decision, Allow)
    assert decision.query == "category=laboratory"


@pytest.mark.smart("SMART-GUARD-04")
async def test_granular_isolation_through_the_reference_server() -> None:
    f = await token_factory()
    app = guarded_app(f)
    token = await f.user("patient/Observation.rs?category=laboratory", patient="p1")
    auth = {"Authorization": f"Bearer {token}"}
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app), base_url="https://ehr.example.org"
    ) as http:
        search = await http.get("/r4/Observation", headers=auth)
        mixed = await http.get(
            "/r4/Observation", params={"category": "laboratory,vital-signs"}, headers=auth
        )
        lab = await http.get("/r4/Observation/o1", headers=auth)
        vitals = await http.get("/r4/Observation/o2", headers=auth)
        other = await http.get("/r4/Observation", params={"category": "vital-signs"}, headers=auth)
    for response in (search, mixed):
        assert [e["resource"]["id"] for e in response.json()["entry"]] == ["o1"]
    assert lab.status_code == 200
    assert vitals.status_code == 404
    assert other.status_code == 403
