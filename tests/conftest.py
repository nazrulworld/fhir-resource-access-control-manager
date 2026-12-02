"""Shared pytest configuration for the fracm test-suite."""

from __future__ import annotations

import os

import pytest
from hypothesis import HealthCheck, settings

settings.register_profile(
    "ci",
    deadline=None,
    max_examples=300,
    suppress_health_check=[HealthCheck.too_slow],
)
settings.register_profile("dev", deadline=None, max_examples=100)
settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE", "dev"))

pytest_plugins = ["tests.support.postgres"]


@pytest.fixture(scope="session")
def anyio_backend() -> str:
    """Run anyio-marked async tests on asyncio only."""
    return "asyncio"
