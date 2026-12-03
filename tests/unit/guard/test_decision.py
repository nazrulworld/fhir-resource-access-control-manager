"""Scope decisions of the guard (US2; FR-007 to FR-010; research R5, R10)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from fracm.guard import (
    Allow,
    EnforcementCapabilities,
    FhirRequest,
    HttpRequest,
    PatientMembership,
    PolicyDecision,
    Refuse,
    SearchConstraint,
)
from fracm.guard.errors import IssueCode, ReasonCode
from fracm.scopes import Interaction
from tests.support.clients import R4
from tests.support.guard import TokenFactory, guarded_app, token_factory

if TYPE_CHECKING:
    from collections.abc import Mapping

    from fracm.config import GuardEndpoint
    from fracm.guard import ValidatedToken
    from fracm.guard.decision import Guard

pytestmark = pytest.mark.anyio
CAPS = EnforcementCapabilities(patient_membership=True, search_constraints=True)


@dataclass
class Policy:
    """A configurable policy that records what it saw."""

    allowed: bool = True
    required: tuple[PatientMembership, ...] = ()
    seen: list[Interaction | None] | None = None

    async def decide(self, request: FhirRequest, token: ValidatedToken) -> PolicyDecision:
        del token
        if self.seen is not None:
            self.seen.append(request.interaction)
        return PolicyDecision(self.allowed, self.required)


async def decide(
    guard: Guard, token: str, method: str, path: str, query: str = "", body: bytes | None = None
) -> Allow | Refuse:
    headers: Mapping[str, str] = {"authorization": f"Bearer {token}"}
    if body is not None:
        headers = {**headers, "content-type": "application/fhir+json"}
    decision = await guard.decide(
        HttpRequest(method, path, query, headers, body), capabilities=CAPS
    )
    assert decision is not None
    return decision


def insufficient(decision: Allow | Refuse, scope: str) -> None:
    assert isinstance(decision, Refuse), decision
    assert decision.status == 403
    assert decision.issue is IssueCode.FORBIDDEN
    assert decision.reason is ReasonCode.INSUFFICIENT_SCOPE
    assert decision.challenge == (
        f'Bearer realm="{R4}", error="insufficient_scope", scope="{scope}"'
    )


def refused_by_policy(decision: Allow | Refuse) -> None:
    assert isinstance(decision, Refuse), decision
    assert (decision.status, decision.reason, decision.challenge) == (403, ReasonCode.POLICY, None)


async def patient_token(f: TokenFactory, scope: str) -> str:
    return await f.user(scope, patient="p1")


OBS = b'{"resourceType": "Observation", "subject": {"reference": "Patient/p1"}}'


@pytest.mark.smart("SMART-GUARD-01")
@pytest.mark.smart("RFC6750-07")
async def test_v2_permissions_per_interaction() -> None:
    f = await token_factory()
    guard = guarded_app(f).guard
    token = await patient_token(f, "patient/Observation.rs")
    assert isinstance(await decide(guard, token, "GET", "/r4/Observation/o1"), Allow)
    assert isinstance(await decide(guard, token, "GET", "/r4/Observation/o1/_history/1"), Allow)
    assert isinstance(await decide(guard, token, "GET", "/r4/Observation", "code=x"), Allow)
    insufficient(
        await decide(guard, token, "POST", "/r4/Observation", body=OBS), "patient/Observation.c"
    )
    insufficient(
        await decide(guard, token, "PUT", "/r4/Observation/o1", body=OBS), "patient/Observation.u"
    )
    insufficient(
        await decide(guard, token, "DELETE", "/r4/Observation/o1"), "patient/Observation.d"
    )
    insufficient(await decide(guard, token, "GET", "/r4/Condition/c1"), "patient/Condition.r")
    insufficient(await decide(guard, token, "GET", "/r4/Condition"), "patient/Condition.s")
    reads_only = await patient_token(f, "patient/Observation.r")
    insufficient(await decide(guard, reads_only, "GET", "/r4/Observation"), "patient/Observation.s")
    insufficient(
        await decide(guard, reads_only, "GET", "/r4/Observation/_history"), "patient/Observation.s"
    )


@pytest.mark.smart("SMART-GUARD-02")
async def test_v1_scopes_match_their_v2_equivalents() -> None:
    f = await token_factory()
    guard = guarded_app(f).guard
    read = await patient_token(f, "patient/Observation.read")
    write = await patient_token(f, "patient/Observation.write")
    assert isinstance(await decide(guard, read, "GET", "/r4/Observation/o1"), Allow)
    assert isinstance(await decide(guard, read, "GET", "/r4/Observation"), Allow)
    insufficient(
        await decide(guard, read, "POST", "/r4/Observation", body=OBS), "patient/Observation.c"
    )
    assert isinstance(await decide(guard, write, "POST", "/r4/Observation", body=OBS), Allow)
    insufficient(await decide(guard, write, "GET", "/r4/Observation/o1"), "patient/Observation.r")


@pytest.mark.smart("SMART-GUARD-05")
async def test_wildcards_cover_every_type_in_their_context() -> None:
    f = await token_factory()
    guard = guarded_app(f).guard
    token = await patient_token(f, "patient/*.rs")
    for path in ("/r4/Observation/o1", "/r4/Encounter/e1", "/r4/Condition"):
        assert isinstance(await decide(guard, token, "GET", path), Allow), path


@pytest.mark.smart("SMART-GUARD-07")
async def test_system_scopes_are_not_patient_limited() -> None:
    f = await token_factory()
    guard = guarded_app(f).guard
    token = await f.backend("system/*.rs")
    allowed = await decide(guard, token, "GET", "/r4/Observation", "code=x")
    assert isinstance(allowed, Allow)
    assert allowed.context is not None
    assert allowed.context.required == ()
    assert allowed.query is None
    assert isinstance(await decide(guard, token, "GET", "/r4/Patient/p2"), Allow)
    insufficient(
        await decide(guard, token, "POST", "/r4/Observation", body=OBS), "system/Observation.c"
    )


@pytest.mark.smart("SMART-GUARD-06")
async def test_user_scopes_need_a_user_access_policy() -> None:
    f = await token_factory()
    token = await f.user("user/Observation.cruds", fhir_user="Practitioner/dr")
    refused_by_policy(await decide(guarded_app(f).guard, token, "GET", "/r4/Observation/o1"))
    seen: list[Interaction | None] = []
    member = PatientMembership("p1", "Observation")
    guard = guarded_app(f, user_access_policy=Policy(required=(member,), seen=seen)).guard
    allowed = await decide(guard, token, "GET", "/r4/Observation/o1")
    assert isinstance(allowed, Allow)
    assert allowed.context is not None
    assert member in allowed.context.required
    assert seen == [Interaction.READ]
    denying = guarded_app(f, user_access_policy=Policy(allowed=False)).guard
    refused_by_policy(await decide(denying, token, "GET", "/r4/Observation/o1"))
    insufficient(await decide(guard, token, "GET", "/r4/Condition/c1"), "user/Condition.r")


async def test_undecidable_requests_need_an_operation_policy() -> None:
    f = await token_factory()
    token = await f.backend("system/*.rs")
    bundle = json.dumps({"resourceType": "Bundle", "type": "transaction", "entry": []}).encode()
    requests: list[tuple[str, str, str, bytes | None]] = [
        ("GET", "/r4/Patient/p1/$everything", "", None),
        ("POST", "/r4/$export", "", None),
        ("POST", "/r4", "", bundle),
        ("GET", "/r4", "_type=Patient", None),
        ("GET", "/r4/_history", "", None),
    ]
    default = guarded_app(f).guard
    for method, path, query, body in requests:
        refused_by_policy(await decide(default, token, method, path, query, body))
    seen: list[Interaction | None] = []
    permissive = guarded_app(f, operation_policy=Policy(seen=seen)).guard
    for method, path, query, body in requests:
        assert isinstance(await decide(permissive, token, method, path, query, body), Allow)
    assert seen == [
        Interaction.OPERATION,
        Interaction.OPERATION,
        Interaction.TRANSACTION,
        Interaction.SEARCH_SYSTEM,
        Interaction.HISTORY_SYSTEM,
    ]


async def test_policy_constraints_must_be_supported() -> None:
    f = await token_factory()
    token = await f.backend("system/*.rs")
    member = PatientMembership("p1", "Patient")
    guard = guarded_app(f, operation_policy=Policy(required=(member,))).guard
    unsupported = await guard.decide(
        HttpRequest("POST", "/r4/$export", "", {"authorization": f"Bearer {token}"}, b""),
        capabilities=EnforcementCapabilities(),
    )
    assert isinstance(unsupported, Refuse)
    assert unsupported.reason is ReasonCode.UNSUPPORTED_CONSTRAINT


async def test_custom_request_parser_replaces_the_mapping() -> None:
    f = await token_factory()
    token = await f.backend("system/Patient.rs")
    calls: list[str] = []

    def parser(
        method: str,
        path: str,
        query: str,
        *,
        endpoint: GuardEndpoint,
        form: Mapping[str, str] | None = None,
        body: bytes | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> FhirRequest:
        del form, body, headers
        calls.append(f"{method} {path} {query}")
        return FhirRequest(
            base_url=endpoint.base_url,
            fhir_version=endpoint.fhir_version,
            method=method,
            interaction=Interaction.READ,
            resource_type="Patient",
            resource_id="p1",
        )

    guard = guarded_app(f, request_parser=parser).guard
    assert isinstance(await decide(guard, token, "GET", "/r4/anything/at/all", "q=1"), Allow)
    assert calls == ["GET /r4/anything/at/all q=1"]


@pytest.mark.smart("SMART-GUARD-04")
async def test_granular_grant_on_a_single_read_is_a_required_constraint() -> None:
    f = await token_factory()
    token = await patient_token(f, "patient/Observation.rs?category=laboratory")
    allowed = await decide(guarded_app(f).guard, token, "GET", "/r4/Observation/o1")
    assert isinstance(allowed, Allow)
    assert allowed.context is not None
    [lab] = [c for c in allowed.context.required if isinstance(c, SearchConstraint)]
    assert lab.resource_type == "Observation"
    assert [sorted((c.name, c.value) for c in a) for a in lab.alternatives] == [
        [("category", "laboratory")]
    ]
    undeclared = await guarded_app(f).guard.decide(
        HttpRequest("GET", "/r4/Observation/o1", "", {"authorization": f"Bearer {token}"}),
        capabilities=EnforcementCapabilities(patient_membership=True),
    )
    assert isinstance(undeclared, Refuse)
    assert undeclared.reason is ReasonCode.UNSUPPORTED_CONSTRAINT
