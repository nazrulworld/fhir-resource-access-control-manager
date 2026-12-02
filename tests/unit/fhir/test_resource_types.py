from __future__ import annotations

import pytest

from fracm.fhir import FhirVersion, is_resource_type, resource_types


@pytest.mark.parametrize(
    ("name", "version", "expected"),
    [
        ("Observation", FhirVersion.R4, True),
        ("Observation", FhirVersion.R5, True),
        ("observation", FhirVersion.R4, False),
        ("Resource", FhirVersion.R5, False),
        ("DomainResource", FhirVersion.R5, False),
        ("DomainResource", FhirVersion.R4, False),
        ("MedicinalProduct", FhirVersion.R4, True),
        ("MedicinalProduct", FhirVersion.R5, False),
        ("ActorDefinition", FhirVersion.R5, True),
        ("ActorDefinition", FhirVersion.R4, False),
        ("SubscriptionTopic", FhirVersion.R4, True),
        ("*", FhirVersion.R4, False),
    ],
)
def test_is_resource_type(name: str, version: FhirVersion, expected: bool) -> None:
    assert is_resource_type(name, version) is expected


def test_resource_types_are_frozensets() -> None:
    for version in FhirVersion:
        types = resource_types(version)
        assert isinstance(types, frozenset)
        assert "Patient" in types


def test_fhir_version_values() -> None:
    assert [v.value for v in FhirVersion] == ["R4", "R5"]
