"""Running the conformance kit against an integrator's guarded FHIR application (FR-022)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol, cast
from urllib.parse import urlsplit

import httpx

from fracm.guard.testing.fixtures import FIXTURES, PATIENT
from fracm.guard.testing.scenarios import SCENARIOS, Scenario

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from pydantic import JsonValue

    from fracm.guard.types import ASGIApp

__all__ = ["ConformanceReport", "ScenarioFailure", "Seeder", "TokenSource", "run_conformance"]


class Seeder(Protocol):
    """Loads the kit's fixtures into the FHIR server under test, keeping their ids."""

    async def seed(self, resources: Sequence[Mapping[str, JsonValue]]) -> None:
        """Store ``resources``."""
        ...


class TokenSource(Protocol):
    """Issues access tokens the guard accepts, for the FHIR base URL under test."""

    async def token(self, scope: str, *, patient: str) -> str:
        """Return a token granting ``scope`` with ``patient`` in context."""
        ...


@dataclass(frozen=True, slots=True)
class ScenarioFailure:
    """A scenario whose answer a conforming server would not give."""

    scenario: str
    problem: str


@dataclass(frozen=True, slots=True)
class ConformanceReport:
    """The result of :func:`run_conformance`."""

    failures: tuple[ScenarioFailure, ...]
    scenarios: int

    @property
    def passed(self) -> bool:
        """Return whether every scenario held."""
        return not self.failures


def _ids(response: httpx.Response) -> set[str] | None:
    try:
        bundle = response.json()
    except ValueError:
        return None
    if not isinstance(bundle, dict):
        return None
    node = cast("dict[str, object]", bundle)
    if node.get("resourceType") != "Bundle":
        return None
    entries = cast("list[dict[str, dict[str, object]]]", node.get("entry") or [])
    return {str(e.get("resource", {}).get("id")) for e in entries}


def _check(scenario: Scenario, response: httpx.Response) -> str | None:
    if response.status_code not in scenario.statuses:
        return f"status {response.status_code}, expected one of {sorted(scenario.statuses)}"
    if scenario.ids is None or response.status_code != 200:
        return None
    ids = _ids(response)
    if ids is None:
        return "a search did not answer with a Bundle"
    if frozenset(ids) != scenario.ids:
        return f"returned {sorted(ids)}, expected exactly {sorted(scenario.ids)}"
    return None


async def run_conformance(
    app: ASGIApp,
    *,
    seeder: Seeder,
    tokens: TokenSource,
    base_url: str,
    scenarios: Sequence[Scenario] = SCENARIOS,
) -> ConformanceReport:
    """Seed the fixtures, run every scenario through ``app`` and report what failed.

    Args:
        app: The FHIR application wrapped in :class:`~fracm.guard.GuardMiddleware`.
        seeder: Loads :data:`~fracm.guard.testing.fixtures.FIXTURES` into the server.
        tokens: Issues tokens for ``base_url``.
        base_url: The guarded FHIR base URL.
        scenarios: The scenarios to run (default: all).
    """
    await seeder.seed(FIXTURES)
    parts = urlsplit(base_url)
    failures: list[ScenarioFailure] = []
    transport = httpx.ASGITransport(app)
    async with httpx.AsyncClient(
        transport=transport, base_url=f"{parts.scheme}://{parts.netloc}"
    ) as http:
        for scenario in scenarios:
            token = await tokens.token(scenario.scope, patient=PATIENT)
            headers = {"Authorization": f"Bearer {token}"}
            if scenario.body is not None:
                headers["Content-Type"] = "application/fhir+json"
            response = await http.request(
                scenario.method,
                f"{parts.path}/{scenario.path}",
                params=list(scenario.params),
                content=scenario.body,
                headers=headers,
            )
            problem = _check(scenario, response)
            if problem is not None:
                failures.append(ScenarioFailure(scenario.name, problem))
    return ConformanceReport(tuple(failures), len(scenarios))
