# pytest-benchmark ships incomplete type information for its fixture and stats objects.
# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false, reportOperatorIssue=false
"""Performance benchmarks (SC-004). Run with ``uv run pytest -m benchmark --benchmark-only``.

The thresholds assume a typical developer machine. Benchmarks are excluded from the default run
and from the coverage gate.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from fracm.scopes import canonicalize, parse_scopes

if TYPE_CHECKING:
    from pytest_benchmark.fixture import BenchmarkFixture

pytestmark = pytest.mark.benchmark

TYPICAL = " ".join(
    [
        "launch/patient",
        "openid",
        "fhirUser",
        "offline_access",
        "patient/Patient.rs",
        "patient/Observation.rs?category=http://terminology.hl7.org/CodeSystem/observation-category|laboratory",
        "patient/Observation.rs?category=http://terminology.hl7.org/CodeSystem/observation-category|vital-signs",
        "patient/Condition.rs",
        "patient/MedicationRequest.rs",
        "patient/AllergyIntolerance.rs",
        "patient/Immunization.rs",
        "patient/Procedure.rs",
        "patient/DiagnosticReport.rs",
        "patient/DocumentReference.rs",
        "patient/Encounter.rs",
        "patient/CarePlan.rs",
        "patient/Goal.rs",
        "patient/Device.rs",
        "patient/Coverage.r",
        "user/Practitioner.r",
    ]
)


def test_typical_request(benchmark: BenchmarkFixture) -> None:
    result = benchmark(lambda: canonicalize(parse_scopes(TYPICAL)))
    assert len(result) == 20
    assert benchmark.stats is not None
    assert benchmark.stats.stats.mean < 0.001


def test_large_request(benchmark: BenchmarkFixture) -> None:
    value = " ".join(f"user/Observation.rs?code=c{i:04d}" for i in range(1000))
    assert 30_000 < len(value) <= 32_768
    result = benchmark(lambda: parse_scopes(value))
    assert len(result) == 1000
    assert not result.errors
    assert benchmark.stats is not None
    assert benchmark.stats.stats.mean < 0.050
