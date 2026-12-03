"""FHIR version support and the resource-type registry.

Example:
    >>> from fracm.fhir import FhirVersion, is_resource_type
    >>> is_resource_type("Observation", FhirVersion.R4)
    True
    >>> is_resource_type("ActorDefinition", FhirVersion.R4)
    False
"""

from fracm.fhir.compartments import patient_compartment
from fracm.fhir.registry import is_resource_type, resource_types
from fracm.fhir.versions import FhirVersion

__all__ = ["FhirVersion", "is_resource_type", "patient_compartment", "resource_types"]
