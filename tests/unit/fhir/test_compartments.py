"""The generated Patient compartment table (feature 005, research R6)."""

from __future__ import annotations

import pytest

from fracm.fhir import FhirVersion, is_resource_type, patient_compartment


def test_observation_links_through_subject_and_performer() -> None:
    for version in FhirVersion:
        assert patient_compartment(version)["Observation"] == ("subject", "performer")


def test_patient_entry_follows_hl7() -> None:
    assert patient_compartment(FhirVersion.R4)["Patient"] == ("link",)
    assert patient_compartment(FhirVersion.R5)["Patient"] == ("{def}", "link")


@pytest.mark.parametrize("shared", ["Medication", "Practitioner", "Organization", "Location"])
def test_shared_types_are_not_in_the_compartment(shared: str) -> None:
    for version in FhirVersion:
        assert shared not in patient_compartment(version)


def test_versions_differ_and_every_type_is_known() -> None:
    r4, r5 = patient_compartment(FhirVersion.R4), patient_compartment(FhirVersion.R5)
    assert set(r4) != set(r5)
    assert all(params for params in (*r4.values(), *r5.values()))
    assert all(is_resource_type(t, FhirVersion.R5) for t in r5)
    with pytest.raises(TypeError):
        r4["Observation"] = ()  # type: ignore[index]
