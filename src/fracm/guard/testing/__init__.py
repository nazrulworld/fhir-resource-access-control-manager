"""The guard conformance kit (FR-022): a reference FHIR server and a scenario runner.

These are test fixtures for integrators, not production components. To check your own FHIR
server, wrap it in :class:`~fracm.guard.GuardMiddleware`, implement a :class:`Seeder` for your
store and a :class:`TokenSource` for your authorization server, then::

    report = await run_conformance(app, seeder=..., tokens=..., base_url="https://.../fhir")
    assert report.passed, report.failures
"""

from fracm.guard.testing.fixtures import FIXTURES, OTHER_PATIENT, PATIENT
from fracm.guard.testing.runner import (
    ConformanceReport,
    ScenarioFailure,
    Seeder,
    TokenSource,
    run_conformance,
)
from fracm.guard.testing.scenarios import SCENARIOS, Scenario
from fracm.guard.testing.server import ReferenceFhirServer

__all__ = [
    "FIXTURES",
    "OTHER_PATIENT",
    "PATIENT",
    "SCENARIOS",
    "ConformanceReport",
    "ReferenceFhirServer",
    "Scenario",
    "ScenarioFailure",
    "Seeder",
    "TokenSource",
    "run_conformance",
]
