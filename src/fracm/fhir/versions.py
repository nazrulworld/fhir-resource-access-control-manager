"""FHIR version selection."""

from __future__ import annotations

from enum import StrEnum

__all__ = ["FhirVersion"]


class FhirVersion(StrEnum):
    """The FHIR release a deployment serves.

    The SMART App Launch IG v2.2.0 is built on FHIR R4 (4.0.1). fracm uses the
    ``fhir.resources.R4B`` models for the R4 line, so resource-type validation for ``R4`` accepts
    the union of the R4B (4.3.0) names and the 4.0.1-only names that R4B removed. This means a
    valid R4 app is never rejected.
    """

    R4 = "R4"
    """FHIR R4 (4.0.1), validated as R4B (4.3.0) plus the 4.0.1-only resource names."""

    R5 = "R5"
    """FHIR R5 (5.0.0)."""
