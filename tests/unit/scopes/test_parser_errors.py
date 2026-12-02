from __future__ import annotations

import pytest

from fracm.scopes import (
    IssueSeverity,
    ParseOptions,
    ReasonCode,
    ScopeSyntaxError,
    parse_scope,
    parse_scopes,
)

LAX = ParseOptions(validate_resource_types=False)


@pytest.mark.parametrize(
    ("token", "code"),
    [
        ("Patient/Observation.rs", ReasonCode.UNKNOWN_CONTEXT),
        ("SYSTEM/*.rs", ReasonCode.UNKNOWN_CONTEXT),
        ("patient/observation.rs", ReasonCode.UNKNOWN_RESOURCE_TYPE),
        ("patient/Foo.rs", ReasonCode.UNKNOWN_RESOURCE_TYPE),
        ("patient/.rs", ReasonCode.MISSING_RESOURCE_TYPE),
        ("patient/Observation.", ReasonCode.EMPTY_PERMISSIONS),
        ("patient/Observation.dus", ReasonCode.PERMISSIONS_OUT_OF_ORDER),
        ("patient/Observation.sr", ReasonCode.PERMISSIONS_OUT_OF_ORDER),
        ("patient/Observation.rrs", ReasonCode.DUPLICATE_PERMISSIONS),
        ("patient/Observation.x", ReasonCode.INVALID_PERMISSIONS),
        ("patient/Observation.read?category=x", ReasonCode.INVALID_PERMISSIONS),
        ("patient/Observation.rs?", ReasonCode.INVALID_CONSTRAINT),
        ("patient/Observation.rs?category=", ReasonCode.INVALID_CONSTRAINT),
        ("patient/Observation.rs?=x", ReasonCode.INVALID_CONSTRAINT),
        ("patient/Observation.rs?category", ReasonCode.INVALID_CONSTRAINT),
        ("patient/Observation.rs?category=%ZZ", ReasonCode.INVALID_CONSTRAINT),
        ("patient/Observation.rs?category=%FF", ReasonCode.INVALID_CONSTRAINT),
        ("patient/Observation.rs?bad|name=x", ReasonCode.INVALID_CONSTRAINT),
        ("launch/Patient", ReasonCode.LAUNCH_TYPE_NOT_LOWERCASE),
        ("launch/", ReasonCode.INVALID_LAUNCH_SCOPE),
        ("launch?role=x", ReasonCode.INVALID_LAUNCH_SCOPE),
        ("launch/patient-x", ReasonCode.INVALID_LAUNCH_SCOPE),
        ("launch/patient?foo=bar", ReasonCode.INVALID_LAUNCH_SCOPE),
        ("launch/relatedperson?role=urn:a:b&role=urn:a:c", ReasonCode.MULTIPLE_ROLES),
        ("launch/relatedperson?role=friend", ReasonCode.INVALID_ROLE),
        ('bad"token', ReasonCode.INVALID_CHARACTERS),
        ("bad\\token", ReasonCode.INVALID_CHARACTERS),
        ("bad\x01token", ReasonCode.INVALID_CHARACTERS),
        ("café", ReasonCode.INVALID_CHARACTERS),
        ("http://smarthealthit.org/fhir/scopes/openid", ReasonCode.UNRECOGNIZED_SCOPE),
        ("http://openid.net/specs/openid-connect-core-1_0#email", ReasonCode.UNRECOGNIZED_SCOPE),
    ],
)
def test_invalid_tokens(token: str, code: ReasonCode) -> None:
    with pytest.raises(ScopeSyntaxError) as info:
        parse_scope(token)
    assert info.value.issue.code is code
    assert info.value.issue.severity is IssueSeverity.ERROR
    assert info.value.issue.token == token


@pytest.mark.parametrize(
    ("token", "code"),
    [
        ("patient/observation.rs", ReasonCode.UNKNOWN_RESOURCE_TYPE),
        ("patient/Obs3rvation.rs", ReasonCode.UNKNOWN_RESOURCE_TYPE),
    ],
)
def test_resource_type_shape_checked_even_without_validation(token: str, code: ReasonCode) -> None:
    with pytest.raises(ScopeSyntaxError) as info:
        parse_scope(token, options=LAX)
    assert info.value.issue.code is code


def test_one_invalid_token_does_not_stop_the_others() -> None:
    result = parse_scopes("patient/Observation.sr openid patient/Foo.rs launch/patient")
    assert len(result) == 2
    assert [i.code for i in result.errors] == [
        ReasonCode.PERMISSIONS_OUT_OF_ORDER,
        ReasonCode.UNKNOWN_RESOURCE_TYPE,
    ]


def test_limits() -> None:
    too_many = parse_scopes(" ".join(["openid"] * 3), options=ParseOptions(max_scopes=2))
    assert not too_many
    assert [i.code for i in too_many.errors] == [ReasonCode.TOO_MANY_SCOPES]

    too_long = parse_scopes("openid fhirUser", options=ParseOptions(max_length=10))
    assert not too_long
    assert [i.code for i in too_long.errors] == [ReasonCode.SCOPE_STRING_TOO_LONG]


def test_warnings() -> None:
    result = parse_scopes("patient/*.rs?category=x patient/Observation.rs?code:in=http://vs")
    assert len(result) == 2
    assert [w.code for w in result.warnings] == [
        ReasonCode.WILDCARD_WITH_CONSTRAINT,
        ReasonCode.EXPERIMENTAL_CONSTRAINT,
    ]
