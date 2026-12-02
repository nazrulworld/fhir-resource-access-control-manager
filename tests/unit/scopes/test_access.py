from __future__ import annotations

import pytest

from fracm.scopes import (
    AccessDecision,
    AccessOutcome,
    Constraint,
    Interaction,
    ScopeContext,
    check_access,
    parse_scopes,
)

P, U, S = ScopeContext.PATIENT, ScopeContext.USER, ScopeContext.SYSTEM
CAT = "http://terminology.hl7.org/CodeSystem/observation-category"
LAB = Constraint("category", f"{CAT}|laboratory")
VITALS = Constraint("category", f"{CAT}|vital-signs")


def decide(
    scopes: str,
    interaction: Interaction,
    resource_type: str | None = "Observation",
    context: ScopeContext = P,
) -> AccessDecision:
    return check_access(
        parse_scopes(scopes),
        context=context,
        interaction=interaction,
        resource_type=resource_type,
    )


@pytest.mark.smart("SMART-SCOPES-06")
def test_story2_scenario1_write_does_not_imply_read() -> None:
    assert decide("patient/Observation.c", Interaction.READ).outcome is AccessOutcome.DENY


@pytest.mark.smart("SMART-SCOPES-05")
def test_story2_scenario2_wildcard() -> None:
    decision = decide("patient/*.rs", Interaction.SEARCH_TYPE, "Condition")
    assert decision.outcome is AccessOutcome.ALLOW


@pytest.mark.smart("SMART-SCOPES-13")
def test_story2_scenario3_contexts_differ() -> None:
    assert decide("user/Observation.rs", Interaction.READ, context=S).outcome is (
        AccessOutcome.DENY
    )


def test_story2_scenario4_single_constraint() -> None:
    decision = decide(f"patient/Observation.rs?category={CAT}|laboratory", Interaction.SEARCH_TYPE)
    assert decision.outcome is AccessOutcome.ALLOW_WITH_CONSTRAINTS
    assert decision.alternatives == (frozenset({LAB}),)
    assert bool(decision)


def test_story2_scenario5_alternatives() -> None:
    decision = decide(
        f"patient/Observation.rs?category={CAT}|laboratory "
        f"patient/Observation.rs?category={CAT}|vital-signs",
        Interaction.SEARCH_TYPE,
    )
    assert decision.outcome is AccessOutcome.ALLOW_WITH_CONSTRAINTS
    assert decision.alternatives == (frozenset({LAB}), frozenset({VITALS}))
    assert len(decision.matched) == 2


def test_story2_scenario6_unconstrained_subsumes() -> None:
    decision = decide(
        f"patient/Observation.rs?category={CAT}|laboratory patient/Observation.rs",
        Interaction.SEARCH_TYPE,
    )
    assert decision.outcome is AccessOutcome.ALLOW
    assert decision.alternatives == ()
    assert [str(m) for m in decision.matched] == ["patient/Observation.rs"]


def test_superset_alternatives_are_removed() -> None:
    decision = decide(
        f"patient/Observation.rs?category={CAT}|laboratory "
        f"patient/Observation.rs?category={CAT}|laboratory&code=x",
        Interaction.SEARCH_TYPE,
    )
    assert decision.alternatives == (frozenset({LAB}),)


@pytest.mark.smart("SMART-SCOPES-04")
def test_story2_scenario7_update_covers_patch() -> None:
    assert decide("patient/Patient.u", Interaction.PATCH, "Patient").outcome is (
        AccessOutcome.ALLOW
    )


@pytest.mark.smart("SMART-SCOPES-04")
def test_story2_scenario8_history() -> None:
    assert decide("patient/Observation.s", Interaction.HISTORY_TYPE).outcome is (
        AccessOutcome.ALLOW
    )
    assert decide("patient/Observation.r", Interaction.HISTORY_INSTANCE).outcome is (
        AccessOutcome.ALLOW
    )
    assert decide("patient/Observation.r", Interaction.VREAD).outcome is AccessOutcome.ALLOW
    assert decide("patient/Observation.r", Interaction.HISTORY_TYPE).outcome is (AccessOutcome.DENY)


def test_system_level_interactions_need_wildcard() -> None:
    assert decide("system/*.s", Interaction.SEARCH_SYSTEM, None, S).outcome is (AccessOutcome.ALLOW)
    assert decide("system/Observation.s", Interaction.SEARCH_SYSTEM, None, S).outcome is (
        AccessOutcome.DENY
    )
    assert decide("system/*.s", Interaction.HISTORY_SYSTEM, None, S).outcome is (
        AccessOutcome.ALLOW
    )


@pytest.mark.parametrize(
    "interaction", [Interaction.OPERATION, Interaction.BATCH, Interaction.TRANSACTION]
)
def test_not_determinable(interaction: Interaction) -> None:
    decision = decide("patient/*.cruds", interaction)
    assert decision.outcome is AccessOutcome.NOT_DETERMINABLE
    assert not decision


def test_resource_type_argument_validation() -> None:
    with pytest.raises(ValueError, match="required"):
        decide("patient/*.rs", Interaction.READ, None)
    with pytest.raises(ValueError, match="must be None"):
        decide("patient/*.rs", Interaction.SEARCH_SYSTEM, "Observation")


def test_deny_is_falsy_and_matched_is_sorted() -> None:
    assert not decide("", Interaction.READ)
    decision = decide("patient/Observation.r patient/*.r", Interaction.READ)
    assert [str(m) for m in decision.matched] == ["patient/*.r", "patient/Observation.r"]
