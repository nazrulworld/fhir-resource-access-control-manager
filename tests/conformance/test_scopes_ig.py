"""Conformance tests for SMART App Launch v2.2.0 scope statements.

Each test is linked to an entry in ``statements.toml`` with ``@pytest.mark.smart``.
"""

from __future__ import annotations

import pytest

from fracm.scopes import (
    AccessOutcome,
    Constraint,
    CustomScope,
    IdentityScope,
    IdentityScopeName,
    Interaction,
    LaunchScope,
    Permission,
    ReasonCode,
    RefreshScope,
    RefreshScopeName,
    ResourceScope,
    ScopeContext,
    ScopeKind,
    ScopeNotSubsetError,
    ScopeSyntax,
    check_access,
    check_refresh_scope,
    negotiate,
    parse_scope,
    parse_scopes,
    render_scopes,
)

P, U, S = ScopeContext.PATIENT, ScopeContext.USER, ScopeContext.SYSTEM
LAB = "http://terminology.hl7.org/CodeSystem/observation-category|laboratory"


def perms(letters: str) -> Permission:
    return Permission.from_letters(letters)


@pytest.mark.smart("SMART-SCOPES-01")
@pytest.mark.parametrize(
    ("token", "ctx", "rtype", "letters"),
    [
        ("patient/Observation.rs", P, "Observation", "rs"),
        ("patient/Patient.r", P, "Patient", "r"),
        ("patient/*.cruds", P, "*", "cruds"),
        ("user/Observation.rs", U, "Observation", "rs"),
        ("user/Appointment.cruds", U, "Appointment", "cruds"),
        ("system/Observation.rs", S, "Observation", "rs"),
        ("system/*.rs", S, "*", "rs"),
        ("system/Encounter.cud", S, "Encounter", "cud"),
    ],
)
def test_ig_resource_scope_examples(
    token: str, ctx: ScopeContext, rtype: str, letters: str
) -> None:
    assert parse_scope(token) == ResourceScope(ctx, rtype, perms(letters))


@pytest.mark.smart("SMART-SCOPES-02")
@pytest.mark.smart("SMART-SCOPES-03")
@pytest.mark.parametrize(
    ("token", "code"),
    [
        ("patient/Observation.dus", ReasonCode.PERMISSIONS_OUT_OF_ORDER),
        ("patient/Observation.", ReasonCode.EMPTY_PERMISSIONS),
        ("patient/Observation.rrs", ReasonCode.DUPLICATE_PERMISSIONS),
    ],
)
def test_permissions_must_be_in_order_subsequence(token: str, code: ReasonCode) -> None:
    result = parse_scopes(token)
    assert not result
    assert [i.code for i in result.errors] == [code]


@pytest.mark.smart("SMART-SCOPES-04")
@pytest.mark.parametrize(
    ("granted", "interaction", "allowed"),
    [
        ("c", Interaction.CREATE, True),
        ("r", Interaction.READ, True),
        ("r", Interaction.VREAD, True),
        ("r", Interaction.HISTORY_INSTANCE, True),
        ("u", Interaction.UPDATE, True),
        ("u", Interaction.PATCH, True),
        ("d", Interaction.DELETE, True),
        ("s", Interaction.SEARCH_TYPE, True),
        ("s", Interaction.HISTORY_TYPE, True),
        ("r", Interaction.SEARCH_TYPE, False),
        ("s", Interaction.READ, False),
    ],
)
def test_permission_semantics(granted: str, interaction: Interaction, allowed: bool) -> None:
    decision = check_access(
        parse_scopes(f"patient/Observation.{granted}"),
        context=P,
        interaction=interaction,
        resource_type="Observation",
    )
    assert bool(decision) is allowed


@pytest.mark.smart("SMART-SCOPES-05")
def test_wildcard_covers_future_types() -> None:
    granted = parse_scopes("patient/*.rs")
    decision = check_access(
        granted, context=P, interaction=Interaction.READ, resource_type="NotYetInvented"
    )
    assert decision.outcome is AccessOutcome.ALLOW


@pytest.mark.smart("SMART-SCOPES-06")
def test_write_does_not_imply_read() -> None:
    decision = check_access(
        parse_scopes("patient/Observation.c"),
        context=P,
        interaction=Interaction.READ,
        resource_type="Observation",
    )
    assert decision.outcome is AccessOutcome.DENY


@pytest.mark.smart("SMART-SCOPES-07")
@pytest.mark.smart("SMART-SCOPES-08")
def test_scope_equivalence_and_factoring() -> None:
    split = parse_scopes("patient/Observation.r patient/Observation.s")
    assert render_scopes(split) == "patient/Observation.rs"
    assert split.covers(parse_scopes("patient/Observation.rs"))


@pytest.mark.smart("SMART-SCOPES-09")
def test_granular_scope_example() -> None:
    scope = parse_scope(f"patient/Observation.rs?category={LAB}")
    assert isinstance(scope, ResourceScope)
    assert scope.constraints == frozenset({Constraint("category", LAB)})


@pytest.mark.smart("SMART-SCOPES-10")
@pytest.mark.parametrize(
    "token",
    [
        "patient/Observation.rs?code:in=http://valueset.example.org/ValueSet/diabetes-codes",
        "patient/Observation.rs?patient.birthdate=1990",
        "patient/Observation.rs?_filter=category%20eq%20laboratory",
    ],
)
def test_experimental_granular_features_are_flagged(token: str) -> None:
    result = parse_scopes(token)
    assert len(result) == 1
    assert [w.code for w in result.warnings] == [ReasonCode.EXPERIMENTAL_CONSTRAINT]


@pytest.mark.smart("SMART-SCOPES-11")
@pytest.mark.parametrize(
    ("token", "letters"),
    [
        ("patient/Observation.read", "rs"),
        ("patient/Observation.write", "cud"),
        ("patient/Observation.*", "cruds"),
        ("user/*.read", "rs"),
    ],
)
def test_v1_scopes_map_to_v2(token: str, letters: str) -> None:
    scope = parse_scope(token)
    assert isinstance(scope, ResourceScope)
    assert scope.permissions == perms(letters)
    assert scope.syntax is ScopeSyntax.V1


@pytest.mark.smart("SMART-SCOPES-12")
def test_v1_requests_get_v1_grants() -> None:
    result = negotiate("patient/Observation.read", allowed=parse_scopes("patient/*.rs"))
    assert result.scope_string == "patient/Observation.read"


@pytest.mark.smart("SMART-SCOPES-13")
def test_contexts_are_not_interchangeable() -> None:
    granted = parse_scopes("user/Observation.rs")
    for ctx in (P, S):
        decision = check_access(
            granted, context=ctx, interaction=Interaction.READ, resource_type="Observation"
        )
        assert decision.outcome is AccessOutcome.DENY


@pytest.mark.smart("SMART-SCOPES-14")
def test_launch_scopes() -> None:
    result = parse_scopes("launch launch/patient launch/encounter")
    assert set(result) == {LaunchScope(), LaunchScope("patient"), LaunchScope("encounter")}


@pytest.mark.smart("SMART-SCOPES-15")
def test_launch_types_are_lowercase() -> None:
    assert parse_scope("launch/imagingstudy") == LaunchScope("imagingstudy")
    assert [i.code for i in parse_scopes("launch/ImagingStudy").errors] == [
        ReasonCode.LAUNCH_TYPE_NOT_LOWERCASE
    ]


@pytest.mark.smart("SMART-SCOPES-16")
def test_launch_roles() -> None:
    friend = "https://example.org/roles/friend"
    assert parse_scope(f"launch/relatedperson?role={friend}") == LaunchScope(
        "relatedperson", friend
    )
    errors = parse_scopes(
        f"launch/relatedperson?role={friend}&role=https://example.org/roles/neighbor "
        "launch/relatedperson?role=friend"
    ).errors
    assert [i.code for i in errors] == [ReasonCode.MULTIPLE_ROLES, ReasonCode.INVALID_ROLE]


@pytest.mark.smart("SMART-SCOPES-17")
def test_identity_scopes_request_id_token_with_fhir_user() -> None:
    result = negotiate("openid fhirUser", allowed=parse_scopes("openid fhirUser"))
    assert result.requirements.id_token
    assert result.requirements.fhir_user_claim


@pytest.mark.smart("SMART-SCOPES-18")
def test_refresh_scopes() -> None:
    assert parse_scope("offline_access") == RefreshScope(RefreshScopeName.OFFLINE)
    assert parse_scope("online_access") == RefreshScope(RefreshScopeName.ONLINE)


@pytest.mark.smart("SMART-SCOPES-19")
def test_extension_scopes() -> None:
    result = parse_scopes("launch/patient patient/*.rs __profilePhoto.manage")
    assert CustomScope("__profilePhoto.manage") in result
    assert parse_scope("http://example.com/scope-name").kind is ScopeKind.CUSTOM


@pytest.mark.smart("SMART-SCOPES-20")
def test_uri_representation() -> None:
    assert parse_scope("http://smarthealthit.org/fhir/scopes/patient/*.r") == parse_scope(
        "patient/*.r"
    )
    assert parse_scope("http://openid.net/specs/openid-connect-core-1_0#openid") == (
        IdentityScope(IdentityScopeName.OPENID)
    )
    assert render_scopes(parse_scopes("patient/*.r openid"), uri=True) == (
        "http://openid.net/specs/openid-connect-core-1_0#openid "
        "http://smarthealthit.org/fhir/scopes/patient/*.r"
    )


@pytest.mark.smart("SMART-SCOPES-21")
def test_patient_scopes_require_patient_context() -> None:
    result = negotiate("patient/Observation.rs", allowed=parse_scopes("patient/*.rs"))
    assert result.requirements.patient


@pytest.mark.smart("SMART-SCOPES-22")
def test_granted_scope_may_differ_and_is_authoritative() -> None:
    result = negotiate("patient/*.cruds", allowed=parse_scopes("patient/*.rs"))
    assert result.scope_string == "patient/*.rs"
    assert parse_scopes(result.scope_string) == result.granted


@pytest.mark.smart("SMART-SCOPES-23")
def test_refresh_scope_must_be_subset() -> None:
    original = parse_scopes("patient/*.rs openid fhirUser offline_access")
    assert check_refresh_scope("patient/Observation.rs", original=original) == parse_scopes(
        "patient/Observation.rs"
    )
    with pytest.raises(ScopeNotSubsetError):
        check_refresh_scope("patient/Observation.c", original=original)


@pytest.mark.smart("SMART-SCOPES-24")
def test_rfc6749_scope_token_charset() -> None:
    result = parse_scopes('patient/Observation.rs bad"token back\\slash')
    assert len(result) == 1
    assert [i.code for i in result.errors] == [ReasonCode.INVALID_CHARACTERS] * 2


def test_story1_acceptance_scenario_1() -> None:
    result = parse_scopes("launch/patient patient/Observation.rs openid fhirUser offline_access")
    assert set(result) == {
        LaunchScope("patient"),
        ResourceScope(P, "Observation", perms("rs")),
        IdentityScope(IdentityScopeName.OPENID),
        IdentityScope(IdentityScopeName.FHIR_USER),
        RefreshScope(RefreshScopeName.OFFLINE),
    }
    assert not result.issues
