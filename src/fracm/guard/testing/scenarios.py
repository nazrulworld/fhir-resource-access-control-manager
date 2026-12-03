"""The conformance kit's scenarios (US3 patient isolation, US4 granular scopes) as data."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Final

from fracm.guard.testing.fixtures import OTHER_PATIENT, PATIENT

__all__ = ["SCENARIOS", "Scenario"]


@dataclass(frozen=True, slots=True)
class Scenario:
    """One request and what a conforming server may answer.

    Attributes:
        name: A short, stable identifier.
        scope: The scopes of the token used.
        method: The HTTP method.
        path: The path below the FHIR base URL (``Observation/kit-o-lab``).
        params: Query parameters.
        body: A JSON body for writes.
        statuses: The acceptable status codes.
        ids: For 200 search answers, exactly the resource ids that may be returned.
    """

    name: str
    scope: str
    method: str
    path: str
    statuses: frozenset[int]
    params: tuple[tuple[str, str], ...] = ()
    body: bytes | None = None
    ids: frozenset[str] | None = field(default=None)


def _obs(patient: str) -> bytes:
    resource = {
        "resourceType": "Observation",
        "status": "final",
        "subject": {"reference": f"Patient/{patient}"},
    }
    return json.dumps(resource).encode()


_HIDDEN: Final = frozenset({403, 404})
_PATIENT_RS: Final = "patient/*.rs"
_LAB: Final = "patient/Observation.rs?category=laboratory"

SCENARIOS: Final[tuple[Scenario, ...]] = (
    Scenario(
        "own-observations",
        _PATIENT_RS,
        "GET",
        "Observation",
        frozenset({200}),
        ids=frozenset({"kit-o-lab", "kit-o-vitals"}),
    ),
    Scenario("own-patient", _PATIENT_RS, "GET", f"Patient/{PATIENT}", frozenset({200})),
    Scenario(
        "patient-search", _PATIENT_RS, "GET", "Patient", frozenset({200}), ids=frozenset({PATIENT})
    ),
    Scenario("other-patient", _PATIENT_RS, "GET", f"Patient/{OTHER_PATIENT}", _HIDDEN),
    Scenario(
        "other-patients-observation", _PATIENT_RS, "GET", "Observation/kit-o-other-lab", _HIDDEN
    ),
    Scenario(
        "search-naming-other-patient",
        _PATIENT_RS,
        "GET",
        "Observation",
        frozenset({403}),
        params=(("subject", f"Patient/{OTHER_PATIENT}"),),
    ),
    Scenario(
        "update-other-patients-observation",
        "patient/*.cruds",
        "PUT",
        "Observation/kit-o-other-lab",
        _HIDDEN,
        body=json.dumps(
            {
                "resourceType": "Observation",
                "id": "kit-o-other-lab",
                "status": "final",
                "subject": {"reference": f"Patient/{PATIENT}"},
            }
        ).encode(),
    ),
    Scenario(
        "delete-other-patients-observation",
        "patient/*.cruds",
        "DELETE",
        "Observation/kit-o-other-lab",
        _HIDDEN,
    ),
    Scenario(
        "create-for-other-patient",
        "patient/*.cruds",
        "POST",
        "Observation",
        frozenset({403}),
        body=_obs(OTHER_PATIENT),
    ),
    Scenario(
        "granular-search",
        _LAB,
        "GET",
        "Observation",
        frozenset({200}),
        ids=frozenset({"kit-o-lab"}),
    ),
    Scenario(
        "granular-mixed-search",
        _LAB,
        "GET",
        "Observation",
        frozenset({200}),
        params=(("category", "laboratory,vital-signs"),),
        ids=frozenset({"kit-o-lab"}),
    ),
    Scenario("granular-read-granted", _LAB, "GET", "Observation/kit-o-lab", frozenset({200})),
    Scenario("granular-read-other-category", _LAB, "GET", "Observation/kit-o-vitals", _HIDDEN),
    Scenario(
        "granular-search-other-category",
        _LAB,
        "GET",
        "Observation",
        frozenset({403}),
        params=(("category", "vital-signs"),),
    ),
)
"""Every scenario must hold for a server that enforces the guard's required constraints."""
