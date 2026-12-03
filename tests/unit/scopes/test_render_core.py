from __future__ import annotations

import random

import pytest

from fracm.scopes import ScopeSet, ScopeSyntax, canonicalize, parse_scopes, render_scopes


@pytest.mark.smart("SMART-SCOPES-07")
@pytest.mark.smart("SMART-SCOPES-08")
def test_story4_scenario1_merge() -> None:
    scopes = parse_scopes("patient/Observation.r patient/Observation.s patient/Observation.rs")
    assert render_scopes(scopes) == "patient/Observation.rs"


def test_story4_scenario2_subsumption() -> None:
    assert render_scopes(parse_scopes("patient/*.rs patient/Observation.r")) == "patient/*.rs"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("patient/*.rs patient/Medication.rs", "patient/*.rs patient/Medication.rs"),
        ("patient/*.rs patient/Practitioner.r", "patient/*.rs patient/Practitioner.r"),
        (
            "patient/*.rs patient/Medication.rs?code=x",
            "patient/*.rs patient/Medication.rs?code=x",
        ),
        ("patient/*.cruds patient/Observation.rs", "patient/*.cruds"),
        ("patient/*.cruds patient/Encounter.r", "patient/*.cruds"),
        ("user/*.rs user/Medication.rs", "user/*.rs"),
        ("system/*.rs system/Practitioner.rs", "system/*.rs"),
        ("patient/Medication.rs patient/Medication.r", "patient/Medication.rs"),
    ],
)
def test_patient_wildcards_keep_explicit_shared_types(raw: str, expected: str) -> None:
    """A ``patient/`` wildcard does not absorb a scope for a shared type.

    Types outside the Patient compartment are read by the guard only with an explicit scope
    (feature 005 FR-014), so the explicit scope must survive canonicalisation.
    """
    assert render_scopes(parse_scopes(raw)) == expected


def test_story4_scenario3_order_independent() -> None:
    tokens = [
        "user/Observation.rs",
        "patient/Patient.r",
        "fhirUser",
        "launch/patient",
        "offline_access",
        "openid",
        "system/*.rs",
        "patient/*.s",
        "launch",
        "__custom",
        "email",
        "launch/relatedperson?role=urn:x:y",
        "patient/Observation.rs?category=b",
        "patient/Observation.rs?category=a",
    ]
    expected = (
        "openid fhirUser launch launch/patient launch/relatedperson?role=urn:x:y offline_access "
        "patient/*.s patient/Observation.rs?category=a patient/Observation.rs?category=b "
        "patient/Patient.r user/Observation.rs system/*.rs __custom email"
    )
    rng = random.Random(42)
    for _ in range(10):
        rng.shuffle(tokens)
        assert render_scopes(parse_scopes(" ".join(tokens))) == expected


@pytest.mark.smart("SMART-SCOPES-12")
def test_v1_rendering() -> None:
    scopes = parse_scopes("patient/Observation.rs patient/Patient.cud user/*.cruds")
    assert render_scopes(scopes, syntax=ScopeSyntax.V1) == (
        "patient/Observation.read patient/Patient.write user/*.*"
    )
    constrained = parse_scopes("patient/Observation.rs?category=x patient/Encounter.r")
    assert render_scopes(constrained, syntax=ScopeSyntax.V1) == (
        "patient/Encounter.r patient/Observation.rs?category=x"
    )


def test_canonicalize_keeps_diagnostics_and_v1_marker() -> None:
    parsed = parse_scopes("patient/Observation.read patient/Observation.read bogus.\x01")
    canonical = canonicalize(parsed)
    assert canonical.issues == parsed.issues
    assert canonical.requested_syntax is ScopeSyntax.V1
    (scope,) = canonical.resource_scopes()
    assert scope.syntax is ScopeSyntax.V1
    mixed = canonicalize(parse_scopes("patient/Observation.read patient/Observation.c"))
    (merged,) = mixed.resource_scopes()
    assert merged.syntax is ScopeSyntax.V2


def test_empty() -> None:
    assert render_scopes(ScopeSet()) == ""
