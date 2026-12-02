from __future__ import annotations

import dataclasses
import itertools

import pytest

from fracm.scopes import (
    Constraint,
    CustomScope,
    IdentityScope,
    IdentityScopeName,
    LaunchScope,
    Permission,
    RefreshScope,
    RefreshScopeName,
    ResourceScope,
    ScopeContext,
    ScopeKind,
    ScopeSyntax,
    UnrecognizedScope,
)
from fracm.scopes.model import encode_component, v1_permission

P = ScopeContext.PATIENT


def test_permission_flag_arithmetic() -> None:
    rs = Permission.R | Permission.S
    assert Permission.R in rs
    assert Permission.C not in rs
    assert (rs & Permission.R) == Permission.R
    assert not Permission.NONE


@pytest.mark.parametrize(
    "letters",
    ["".join(c) for n in range(1, 6) for c in itertools.combinations("cruds", n)],
)
def test_permission_letters_round_trip(letters: str) -> None:
    assert Permission.from_letters(letters).to_letters() == letters


@pytest.mark.parametrize("letters", ["", "sr", "rr", "x", "dus"])
def test_permission_from_letters_rejects(letters: str) -> None:
    with pytest.raises(ValueError, match=r"permissions|subsequence"):
        Permission.from_letters(letters)


def test_v1_permission_mapping() -> None:
    assert v1_permission("read") == Permission.R | Permission.S
    assert v1_permission("write") == Permission.C | Permission.U | Permission.D
    assert v1_permission("*") == Permission.from_letters("cruds")
    assert v1_permission("rs") is None


@pytest.mark.parametrize(
    ("name", "experimental"),
    [("code:in", True), ("patient.birthdate", True), ("_filter", True), ("category", False)],
)
def test_constraint_experimental(name: str, experimental: bool) -> None:
    assert Constraint(name, "x").experimental is experimental


@pytest.mark.parametrize(("name", "value"), [("", "x"), ("a", "")])
def test_constraint_requires_name_and_value(name: str, value: str) -> None:
    with pytest.raises(ValueError, match="non-empty"):
        Constraint(name, value)


def test_constraint_str_encodes_structural_characters() -> None:
    assert str(Constraint("category", "a|b")) == "category=a|b"
    assert str(Constraint("x", "a&b%c d")) == "x=a%26b%25c%20d"
    assert encode_component("é") == "%C3%A9"


def test_resource_scope_equality_ignores_raw_and_syntax() -> None:
    a = ResourceScope(P, "Observation", Permission.R | Permission.S, raw="x")
    b = ResourceScope(P, "Observation", Permission.R | Permission.S, syntax=ScopeSyntax.V1)
    assert a == b
    assert hash(a) == hash(b)
    assert a.kind is ScopeKind.RESOURCE


def test_resource_scope_validation() -> None:
    with pytest.raises(ValueError, match="permission"):
        ResourceScope(P, "Observation", Permission.NONE)
    with pytest.raises(ValueError, match="resource type"):
        ResourceScope(P, "", Permission.R)


def test_resource_scope_properties() -> None:
    wild = ResourceScope(P, "*", Permission.R, frozenset({Constraint("_filter", "x")}))
    assert wild.is_wildcard
    assert wild.is_constrained
    assert wild.experimental
    plain = ResourceScope(P, "Observation", Permission.R)
    assert not plain.is_wildcard
    assert not plain.is_constrained
    assert not plain.experimental


@pytest.mark.parametrize(
    ("letters", "constraints", "v1"),
    [
        ("rs", frozenset[Constraint](), "patient/Observation.read"),
        ("cud", frozenset[Constraint](), "patient/Observation.write"),
        ("cruds", frozenset[Constraint](), "patient/Observation.*"),
        ("r", frozenset[Constraint](), None),
        ("rs", frozenset({Constraint("category", "x")}), None),
    ],
)
def test_to_v1(letters: str, constraints: frozenset[Constraint], v1: str | None) -> None:
    scope = ResourceScope(P, "Observation", Permission.from_letters(letters), constraints)
    assert scope.to_v1() == v1


def test_str_uses_own_syntax() -> None:
    rs = Permission.R | Permission.S
    assert str(ResourceScope(P, "Observation", rs, syntax=ScopeSyntax.V1)) == (
        "patient/Observation.read"
    )
    assert str(ResourceScope(P, "Observation", rs)) == "patient/Observation.rs"
    v1_without_equivalent = ResourceScope(P, "Observation", Permission.R, syntax=ScopeSyntax.V1)
    assert str(v1_without_equivalent) == "patient/Observation.r"
    constrained = ResourceScope(
        P, "Observation", rs, frozenset({Constraint("b", "2"), Constraint("a", "1")})
    )
    assert str(constrained) == "patient/Observation.rs?a=1&b=2"


def test_non_resource_scopes_str_and_kind() -> None:
    assert str(LaunchScope()) == "launch"
    assert str(LaunchScope("patient")) == "launch/patient"
    assert str(LaunchScope("relatedperson", "https://x.org/r?a&b")) == (
        "launch/relatedperson?role=https://x.org/r?a%26b"
    )
    assert LaunchScope("patient", raw="a") == LaunchScope("patient", raw="b")
    assert str(IdentityScope(IdentityScopeName.FHIR_USER)) == "fhirUser"
    assert str(RefreshScope(RefreshScopeName.OFFLINE)) == "offline_access"
    assert str(CustomScope("__x")) == "__x"
    assert str(UnrecognizedScope("email")) == "email"
    kinds = {
        LaunchScope().kind,
        IdentityScope(IdentityScopeName.OPENID).kind,
        RefreshScope(RefreshScopeName.ONLINE).kind,
        CustomScope("__x").kind,
        UnrecognizedScope("x").kind,
    }
    assert kinds == set(ScopeKind) - {ScopeKind.RESOURCE}


def test_value_objects_are_frozen() -> None:
    scope = ResourceScope(P, "Observation", Permission.R)
    with pytest.raises(dataclasses.FrozenInstanceError):
        scope.resource_type = "Patient"  # type: ignore[misc]
