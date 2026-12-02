from __future__ import annotations

import itertools

import pytest

from fracm.fhir import FhirVersion
from fracm.scopes import (
    Constraint,
    CustomScope,
    IdentityScope,
    IdentityScopeName,
    LaunchScope,
    ParseOptions,
    Permission,
    ReasonCode,
    ResourceScope,
    ScopeContext,
    ScopeSyntax,
    UnrecognizedScope,
    parse_scope,
    parse_scopes,
)

P = ScopeContext.PATIENT
ALL_SUBSETS = ["".join(c) for n in range(1, 6) for c in itertools.combinations("cruds", n)]


@pytest.mark.parametrize("letters", ALL_SUBSETS)
def test_every_in_order_permission_subsequence(letters: str) -> None:
    scope = parse_scope(f"patient/Observation.{letters}")
    assert isinstance(scope, ResourceScope)
    assert scope.permissions.to_letters() == letters
    assert scope.syntax is ScopeSyntax.V2


def test_wildcard_and_raw_preserved() -> None:
    scope = parse_scope("system/*.rs")
    assert isinstance(scope, ResourceScope)
    assert scope.is_wildcard
    assert scope.raw == "system/*.rs"


def test_constraints_with_pipe_and_colon() -> None:
    scope = parse_scope("patient/Observation.rs?code=http://loinc.org|1234-5")
    assert isinstance(scope, ResourceScope)
    assert scope.constraints == frozenset({Constraint("code", "http://loinc.org|1234-5")})


def test_percent_decoding_happens_exactly_once() -> None:
    scope = parse_scope("patient/Observation.rs?category=a%257Cb")
    assert isinstance(scope, ResourceScope)
    assert scope.constraints == frozenset({Constraint("category", "a%7Cb")})


def test_plus_is_literal() -> None:
    scope = parse_scope("patient/Observation.rs?code=a+b")
    assert isinstance(scope, ResourceScope)
    assert scope.constraints == frozenset({Constraint("code", "a+b")})


def test_repeated_parameters_are_anded() -> None:
    scope = parse_scope("patient/Observation.rs?category=a&category=b")
    assert isinstance(scope, ResourceScope)
    assert scope.constraints == frozenset(
        {Constraint("category", "a"), Constraint("category", "b")}
    )


def test_launch_scopes() -> None:
    assert parse_scope("launch") == LaunchScope()
    assert parse_scope("launch/encounter") == LaunchScope("encounter")
    assert parse_scope("launch/relatedperson?role=urn:example:friend") == LaunchScope(
        "relatedperson", "urn:example:friend"
    )


def test_custom_unrecognized_and_identity() -> None:
    assert parse_scope("__custom") == CustomScope("__custom")
    assert parse_scope("https://example.org/scopes/thing") == CustomScope(
        "https://example.org/scopes/thing"
    )
    assert parse_scope("urn:example:scope") == CustomScope("urn:example:scope")
    assert parse_scope("profile") == IdentityScope(IdentityScopeName.PROFILE)
    assert parse_scope("email") == UnrecognizedScope("email")
    assert parse_scope("__") == UnrecognizedScope("__")
    assert parse_scope("launcher") == UnrecognizedScope("launcher")
    assert parse_scope("foo/bar.baz") == UnrecognizedScope("foo/bar.baz")
    assert parse_scope("urn:") == UnrecognizedScope("urn:")
    assert parse_scope("1http://x") == UnrecognizedScope("1http://x")


def test_uri_forms() -> None:
    assert parse_scope("http://smarthealthit.org/fhir/scopes/launch/patient") == LaunchScope(
        "patient"
    )
    assert parse_scope("http://openid.net/specs/openid-connect-core-1_0#fhirUser") == (
        IdentityScope(IdentityScopeName.FHIR_USER)
    )


@pytest.mark.parametrize("value", ["", "   ", "\n"])
def test_empty_input(value: str) -> None:
    result = parse_scopes(value)
    assert len(result) == 0
    assert not result.errors
    assert result.requested_syntax is None


def test_non_space_separator_warning() -> None:
    result = parse_scopes("openid\tfhirUser\npatient/Patient.r")
    assert len(result) == 3
    assert [w.code for w in result.warnings] == [ReasonCode.NON_SPACE_SEPARATOR]


def test_requested_syntax() -> None:
    assert parse_scopes("patient/Patient.read openid").requested_syntax is ScopeSyntax.V1
    assert parse_scopes("patient/Patient.rs patient/Observation.read").requested_syntax is (
        ScopeSyntax.V1
    )
    assert parse_scopes("patient/Patient.rs").requested_syntax is ScopeSyntax.V2


def test_fhir_version_option() -> None:
    r5 = ParseOptions(fhir_version=FhirVersion.R5)
    assert parse_scope("patient/ActorDefinition.r", options=r5) == ResourceScope(
        P, "ActorDefinition", Permission.R
    )
    assert not parse_scopes("patient/ActorDefinition.r")


def test_validation_can_be_disabled() -> None:
    lax = ParseOptions(validate_resource_types=False)
    assert parse_scope("patient/Foo.rs", options=lax) == ResourceScope(
        P, "Foo", Permission.R | Permission.S
    )


def test_fhiruser_without_openid_warns_but_parses() -> None:
    result = parse_scopes("fhirUser")
    assert IdentityScope(IdentityScopeName.FHIR_USER) in result
    assert [w.code for w in result.warnings] == [ReasonCode.FHIRUSER_WITHOUT_OPENID]
    assert not parse_scopes("openid fhirUser").warnings
