"""fracm — FHIR Resource Access Control Manager.

A Python toolkit implementing the HL7 `SMART App Launch`_ specification (v2.2.0) so that
integrators can build SMART-enabled FHIR authorization servers and resource servers.

Subpackages:
    fracm.fhir: FHIR version support and resource-type registry.
    fracm.scopes: SMART scope parsing, access decisions, negotiation and rendering.

.. _SMART App Launch: https://hl7.org/fhir/smart-app-launch/
"""

from fracm._version import __version__

__all__ = ["__version__"]
