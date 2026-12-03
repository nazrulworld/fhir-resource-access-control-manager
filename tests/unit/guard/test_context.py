"""Access context and required constraints (data-model.md §4-§5; research R9)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from fracm.config import GuardEndpoint
from fracm.guard.context import (
    SCOPE_KEY,
    AccessContext,
    EnforcementCapabilities,
    GuardNotRun,
    PatientMembership,
    SearchConstraint,
    access_context,
)
from fracm.guard.request import parse_fhir_request
from fracm.scopes import Constraint, parse_scopes

ENDPOINT = GuardEndpoint(base_url="https://ehr.example.org/r4")
MEMBER = PatientMembership("p1", "Observation")
LAB = SearchConstraint("Observation", (frozenset({Constraint("category", "laboratory")}),))


def context(*required: PatientMembership | SearchConstraint) -> AccessContext:
    return AccessContext(
        client_id="app",
        subject="alice",
        fhir_user=None,
        patient="p1",
        encounter=None,
        fhir_context=(),
        scopes=parse_scopes("patient/Observation.rs"),
        expires_at=datetime(2026, 12, 3, tzinfo=UTC),
        request=parse_fhir_request("GET", "/r4/Observation/1", "", endpoint=ENDPOINT),
        required=required,
    )


def test_acknowledgement() -> None:
    ctx = context(MEMBER, LAB)
    assert list(ctx.unacknowledged) == [MEMBER, LAB]
    ctx.acknowledge(LAB)
    assert list(ctx.unacknowledged) == [MEMBER]
    ctx.acknowledge(MEMBER)
    ctx.acknowledge(MEMBER)
    assert not ctx.unacknowledged
    with pytest.raises(ValueError, match="not required"):
        ctx.acknowledge(PatientMembership("p2", "Observation"))


def test_capabilities() -> None:
    none = EnforcementCapabilities()
    assert not none.supports(MEMBER)
    assert not none.supports(LAB)
    both = EnforcementCapabilities(patient_membership=True, search_constraints=True)
    assert both.supports(MEMBER)
    assert both.supports(LAB)
    assert EnforcementCapabilities(patient_membership=True).supports(MEMBER)
    assert not EnforcementCapabilities(patient_membership=True).supports(LAB)


def test_access_context_from_scope() -> None:
    ctx = context()
    assert access_context({SCOPE_KEY: ctx}) is ctx
    for scope in ({}, {SCOPE_KEY: "forged"}):
        with pytest.raises(GuardNotRun):
            access_context(scope)
