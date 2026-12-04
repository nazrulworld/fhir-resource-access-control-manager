"""Test data of the conformance kit: two patients, two Observation categories, shared types."""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from pydantic import JsonValue

__all__ = ["CATEGORY_SYSTEM", "FIXTURES", "OTHER_PATIENT", "PATIENT"]

PATIENT: Final = "kit-p1"
"""The patient in context of the kit's patient tokens."""
OTHER_PATIENT: Final = "kit-p2"
"""A second patient whose data must never reach the kit's patient tokens."""
CATEGORY_SYSTEM: Final = "http://terminology.hl7.org/CodeSystem/observation-category"


def _observation(oid: str, patient: str, category: str) -> dict[str, JsonValue]:
    return {
        "resourceType": "Observation",
        "id": oid,
        "status": "final",
        "subject": {"reference": f"Patient/{patient}"},
        "category": [{"coding": [{"system": CATEGORY_SYSTEM, "code": category}]}],
        "performer": [{"reference": "Practitioner/kit-dr"}],
    }


FIXTURES: Final[tuple[dict[str, JsonValue], ...]] = (
    {"resourceType": "Patient", "id": PATIENT},
    {"resourceType": "Patient", "id": OTHER_PATIENT},
    {"resourceType": "Practitioner", "id": "kit-dr"},
    {"resourceType": "Medication", "id": "kit-med"},
    _observation("kit-o-lab", PATIENT, "laboratory"),
    _observation("kit-o-vitals", PATIENT, "vital-signs"),
    _observation("kit-o-other-lab", OTHER_PATIENT, "laboratory"),
)
"""Load these into the FHIR server under test, ids unchanged, before running the kit."""
