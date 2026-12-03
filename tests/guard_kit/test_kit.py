"""The conformance kit passes a correct server and catches broken ones (FR-022; SC-003, SC-004)."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from fracm.guard import (
    Guard,
    GuardMiddleware,
    InProcessValidator,
    PatientMembership,
    SearchConstraint,
)
from fracm.guard.testing import ReferenceFhirServer, run_conformance
from tests.support.clients import R4
from tests.support.guard import TokenFactory, endpoint, guard_settings, token_factory

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from pydantic import JsonValue

    from fracm.guard import RequiredConstraint
    from fracm.guard.testing.server import Resource
    from fracm.guard.types import Receive, Scope, Send

pytestmark = pytest.mark.anyio


class Tokens:
    def __init__(self, factory: TokenFactory) -> None:
        self.factory = factory

    async def token(self, scope: str, *, patient: str) -> str:
        return await self.factory.user(scope, patient=patient)


class Seeder:
    def __init__(self, server: ReferenceFhirServer) -> None:
        self.server = server

    async def seed(self, resources: Sequence[Mapping[str, JsonValue]]) -> None:
        self.server.seed(resources)


class IgnoresMembership(ReferenceFhirServer):
    """Acknowledges patient membership without applying it."""

    def _allowed(self, resource: Resource, required: tuple[RequiredConstraint, ...]) -> bool:
        kept = tuple(c for c in required if not isinstance(c, PatientMembership))
        return super()._allowed(resource, kept)


class DropsSearchConstraints(ReferenceFhirServer):
    """Acknowledges granular constraints without applying them."""

    def _allowed(self, resource: Resource, required: tuple[RequiredConstraint, ...]) -> bool:
        kept = tuple(c for c in required if not isinstance(c, SearchConstraint))
        return super()._allowed(resource, kept)


class AppliesNothing(ReferenceFhirServer):
    def _allowed(self, resource: Resource, required: tuple[RequiredConstraint, ...]) -> bool:
        del resource, required
        return True


async def run(server_class: type[ReferenceFhirServer]) -> set[str]:
    factory = await token_factory()
    server = server_class(endpoint=endpoint())
    guard = Guard(
        settings=guard_settings(),
        validator=InProcessValidator(factory.inspector, clock=factory.clock),
        clock=factory.clock,
    )
    app = GuardMiddleware(server, guard=guard, capabilities=server.capabilities)
    report = await run_conformance(app, seeder=Seeder(server), tokens=Tokens(factory), base_url=R4)
    assert report.scenarios == 14
    assert report.passed is (not report.failures)
    return {f.scenario for f in report.failures}


@pytest.mark.smart("SMART-GUARD-03")
@pytest.mark.smart("SMART-GUARD-04")
async def test_the_reference_server_conforms() -> None:
    assert await run(ReferenceFhirServer) == set()


async def test_ignoring_patient_membership_is_caught() -> None:
    failures = await run(IgnoresMembership)
    assert {
        "other-patients-observation",
        "update-other-patients-observation",
        "delete-other-patients-observation",
    } <= failures
    assert "granular-read-other-category" not in failures


async def test_dropping_granular_constraints_is_caught() -> None:
    failures = await run(DropsSearchConstraints)
    assert failures == {"granular-read-other-category"}


async def test_applying_nothing_is_caught() -> None:
    failures = await run(AppliesNothing)
    assert {"other-patients-observation", "granular-read-other-category"} <= failures


async def test_the_runner_reports_malformed_and_wrong_answers() -> None:
    from fracm.guard.testing import SCENARIOS  # noqa: PLC0415

    answers = {
        "own-observations": (200, b"not json"),
        "patient-search": (200, b"[]"),
        "granular-search": (200, b'{"resourceType": "OperationOutcome"}'),
        "granular-mixed-search": (
            200,
            b'{"resourceType": "Bundle", "entry": [{"resource": {"id": "kit-o-vitals"}}]}',
        ),
    }
    chosen = [s for s in SCENARIOS if s.name in answers]

    async def scripted(scope: Scope, receive: Receive, send: Send) -> None:
        del receive
        name = chosen[len(calls)].name
        calls.append(name)
        status, body = answers[name]
        await send({"type": "http.response.start", "status": status, "headers": []})
        await send({"type": "http.response.body", "body": body})
        del scope

    calls: list[str] = []

    class Nothing:
        async def seed(self, resources: Sequence[Mapping[str, JsonValue]]) -> None:
            del resources

    class AnyToken:
        async def token(self, scope: str, *, patient: str) -> str:
            del scope, patient
            return "t"

    report = await run_conformance(
        scripted, seeder=Nothing(), tokens=AnyToken(), base_url=R4, scenarios=chosen
    )
    problems = {f.scenario: f.problem for f in report.failures}
    assert not report.passed
    assert problems["own-observations"] == "a search did not answer with a Bundle"
    assert problems["patient-search"] == "a search did not answer with a Bundle"
    assert problems["granular-search"] == "a search did not answer with a Bundle"
    assert problems["granular-mixed-search"].startswith("returned ['kit-o-vitals']")
