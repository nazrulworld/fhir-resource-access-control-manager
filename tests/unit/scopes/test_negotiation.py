from __future__ import annotations

import pytest

from fracm.scopes import (
    Drop,
    InvalidScopeError,
    IssueSeverity,
    LaunchScope,
    NegotiationOptions,
    NegotiationPolicy,
    ReasonCode,
    RefreshScope,
    RefreshScopeName,
    Scope,
    ScopeNotSubsetError,
    ScopeSet,
    UnrecognizedScope,
    check_refresh_scope,
    negotiate,
    parse_scope,
    parse_scopes,
    render_scopes,
)

CAT = "http://terminology.hl7.org/CodeSystem/observation-category"
STRICT = NegotiationOptions(policy=NegotiationPolicy.STRICT)


def codes(drops: tuple[Drop, ...]) -> list[str]:
    return [str(d.code) for d in drops]


@pytest.mark.smart("SMART-SCOPES-22")
def test_scenario1_permissions_reduced_by_client() -> None:
    result = negotiate("patient/*.cruds", allowed=parse_scopes("patient/*.rs"))
    assert result.scope_string == "patient/*.rs"
    assert codes(result.dropped) == ["permissions-reduced-by-client-policy"]
    assert result.dropped[0].granted_instead == (parse_scope("patient/*.rs"),)


@pytest.mark.smart("SMART-SCOPES-12")
def test_scenario2_v1_rendering() -> None:
    result = negotiate("patient/Observation.read", allowed=parse_scopes("patient/*.rs"))
    assert result.scope_string == "patient/Observation.read"
    assert result.dropped == ()


def test_scenario3_constraints_narrowed() -> None:
    allowed = parse_scopes(f"user/Observation.rs?category={CAT}|laboratory")
    result = negotiate("user/Observation.rs", allowed=allowed)
    assert result.granted == allowed
    assert codes(result.dropped) == ["constraints-narrowed"]


@pytest.mark.smart("SMART-SCOPES-23")
def test_scenario4_refresh_subset() -> None:
    original = parse_scopes("patient/*.rs openid fhirUser offline_access")
    assert check_refresh_scope("patient/Observation.rs", original=original) == parse_scopes(
        "patient/Observation.rs"
    )
    with pytest.raises(ScopeNotSubsetError) as info:
        check_refresh_scope("patient/Observation.c openid", original=original)
    assert info.value.excess == (parse_scope("patient/Observation.c"),)


def test_refresh_empty_or_union() -> None:
    original = parse_scopes("patient/Observation.r patient/Observation.s")
    assert check_refresh_scope(None, original=original) is original
    assert check_refresh_scope("  ", original=original) is original
    assert check_refresh_scope(ScopeSet(), original=original) is original
    assert check_refresh_scope("patient/Observation.rs", original=original) == parse_scopes(
        "patient/Observation.rs"
    )
    with pytest.raises(InvalidScopeError):
        check_refresh_scope("patient/Observation.sr", original=original)


def test_scenario5_lenient_and_strict() -> None:
    allowed = parse_scopes("patient/*.rs openid")
    result = negotiate("patient/Observation.rs patient/Foo.rs openid", allowed=allowed)
    assert result.scope_string == "openid patient/Observation.rs"
    assert result.dropped == (Drop("patient/Foo.rs", ReasonCode.INVALID_IN_REQUEST),)
    assert [i.code for i in result.issues] == [ReasonCode.UNKNOWN_RESOURCE_TYPE]

    with pytest.raises(InvalidScopeError) as info:
        negotiate("patient/Observation.rs patient/Foo.rs", allowed=allowed, options=STRICT)
    assert [i.code for i in info.value.issues] == [ReasonCode.UNKNOWN_RESOURCE_TYPE]


@pytest.mark.smart("SMART-SCOPES-21")
def test_scenario6_patient_context_required() -> None:
    result = negotiate("patient/Observation.rs", allowed=parse_scopes("patient/*.rs"))
    assert result.requirements.patient
    assert not result.requirements.ehr_launch


def test_scenario7_wildcard_narrowed() -> None:
    allowed = parse_scopes("patient/Observation.rs patient/Condition.r")
    result = negotiate("patient/*.rs", allowed=allowed)
    assert result.scope_string == "patient/Condition.r patient/Observation.rs"
    assert codes(result.dropped) == ["wildcard-narrowed"]


def test_not_allowed_and_server_support() -> None:
    allowed = parse_scopes("patient/*.cruds openid launch/patient")
    supported = parse_scopes("patient/*.rs openid")
    result = negotiate(
        "patient/Observation.cruds user/Observation.rs launch/patient openid",
        allowed=allowed,
        supported=supported,
    )
    assert result.scope_string == "openid patient/Observation.rs"
    assert sorted(codes(result.dropped)) == [
        "not-allowed-for-client",
        "not-supported-by-server",
        "permissions-reduced-by-server",
    ]
    with pytest.raises(InvalidScopeError) as info:
        negotiate("launch/patient", allowed=allowed, supported=supported, options=STRICT)
    assert codes(info.value.dropped) == ["not-supported-by-server"]


def test_strict_tolerates_client_policy_reductions() -> None:
    result = negotiate("patient/*.cruds", allowed=parse_scopes("patient/*.rs"), options=STRICT)
    assert result.scope_string == "patient/*.rs"


def test_disjoint_constraints_and_types() -> None:
    allowed = parse_scopes(f"patient/Observation.rs?category={CAT}|laboratory patient/Patient.r")
    result = negotiate(f"patient/Observation.rs?category={CAT}|vital-signs", allowed=allowed)
    assert result.scope_string == ""
    assert codes(result.dropped) == ["not-allowed-for-client"]
    result = negotiate("patient/Observation.c", allowed=allowed)
    assert codes(result.dropped) == ["not-allowed-for-client"]


def test_requested_constraint_kept_under_wider_policy() -> None:
    allowed = parse_scopes("patient/*.rs")
    result = negotiate(f"patient/Observation.rs?category={CAT}|laboratory", allowed=allowed)
    assert result.dropped == ()
    assert result.scope_string == f"patient/Observation.rs?category={CAT}|laboratory"


def test_consent_as_callable_and_scope_set() -> None:
    allowed = parse_scopes("patient/*.rs openid fhirUser")

    def no_identity(scope: Scope) -> bool:
        return str(scope) not in {"openid", "fhirUser"}

    result = negotiate("patient/*.rs openid fhirUser", allowed=allowed, consent=no_identity)
    assert result.scope_string == "patient/*.rs"
    assert codes(result.dropped) == ["consent-denied", "consent-denied"]

    approved = parse_scopes("patient/Observation.rs openid")
    result = negotiate("patient/*.rs openid fhirUser", allowed=allowed, consent=approved)
    assert result.scope_string == "openid patient/Observation.rs"
    assert codes(result.dropped) == ["consent-denied", "consent-denied"]


def test_unrecognized_scope_needs_explicit_permission() -> None:
    email = UnrecognizedScope("email")
    both = negotiate("email", allowed=ScopeSet.of(email), supported=ScopeSet.of(email))
    assert both.scope_string == "email"
    client_only = negotiate("email", allowed=ScopeSet.of(email), supported=ScopeSet())
    assert client_only.dropped == (Drop(email, ReasonCode.INVALID_IN_REQUEST),)
    neither = negotiate("email", allowed=ScopeSet())
    assert neither.dropped == (Drop(email, ReasonCode.INVALID_IN_REQUEST),)


@pytest.mark.smart("SMART-SCOPES-18")
def test_online_offline_resolution() -> None:
    allowed = parse_scopes("offline_access online_access")
    result = negotiate("online_access offline_access", allowed=allowed)
    assert result.scope_string == "offline_access"
    assert result.dropped == (
        Drop(
            RefreshScope(RefreshScopeName.ONLINE),
            ReasonCode.SUPERSEDED,
            (RefreshScope(RefreshScopeName.OFFLINE),),
        ),
    )
    assert result.requirements.refresh is RefreshScopeName.OFFLINE

    prefer_online = negotiate(
        "online_access offline_access",
        allowed=allowed,
        options=NegotiationOptions(prefer_offline=False),
    )
    assert prefer_online.scope_string == "online_access"
    assert prefer_online.requirements.refresh is RefreshScopeName.ONLINE


@pytest.mark.smart("SMART-SCOPES-17")
def test_fhiruser_without_openid() -> None:
    allowed = parse_scopes("fhirUser")
    result = negotiate("openid fhirUser", allowed=allowed)
    assert result.scope_string == "fhirUser"
    assert not result.requirements.fhir_user_claim
    assert not result.requirements.id_token
    warnings = [i for i in result.issues if i.severity is IssueSeverity.WARNING]
    assert [w.code for w in warnings] == [ReasonCode.FHIRUSER_WITHOUT_OPENID]
    # The warning is reported once even if the request itself already triggered it.
    again = negotiate("fhirUser", allowed=allowed)
    assert [w.code for w in again.issues] == [ReasonCode.FHIRUSER_WITHOUT_OPENID]


@pytest.mark.smart("SMART-SCOPES-14")
def test_launch_requirements_from_granted_only() -> None:
    allowed = parse_scopes("launch launch/encounter launch/imagingstudy patient/*.rs")
    result = negotiate(
        "launch launch/patient launch/encounter launch/imagingstudy openid", allowed=allowed
    )
    req = result.requirements
    assert req.ehr_launch
    assert req.encounter
    assert not req.patient  # launch/patient was not allowed, so it was dropped
    assert req.other == frozenset({LaunchScope("imagingstudy")})
    assert req.refresh is None
    assert codes(result.dropped) == ["not-allowed-for-client", "not-allowed-for-client"]


def test_scope_string_and_preparsed_input() -> None:
    request = parse_scopes("patient/Observation.read openid")
    result = negotiate(request, allowed=parse_scopes("patient/*.rs openid"))
    assert result.scope_string == render_scopes(result.granted, syntax=request.requested_syntax)
    assert negotiate("", allowed=ScopeSet()).scope_string == ""
