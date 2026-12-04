"""App State in SMART discovery (feature 006 FR-001; app-state.html "Discovery")."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from fracm.config import AppStateSettings, AssociatedEndpoint, FhirEndpointSettings
from fracm.discovery import build_smart_configuration
from tests.support.clients import R4, R5, registry_settings

if TYPE_CHECKING:
    from pydantic import JsonValue

URL = "https://ehr.example.org/appstate"


def documents(app_state: AppStateSettings, **overrides: object) -> dict[str, dict[str, JsonValue]]:
    settings = registry_settings(app_state=app_state, **overrides)
    return {e.base_url: build_smart_configuration(settings, e) for e in settings.endpoints}


@pytest.mark.smart("SMART-APPSTATE-01")
@pytest.mark.smart("SMART-APPSTATE-02")
def test_enabled_at_its_own_address() -> None:
    docs = documents(AppStateSettings(enabled=True, url=URL, fhir_base_urls=(R4,)))
    r4, r5 = docs[R4], docs[R5]
    assert "smart-app-state" in r4["capabilities"]  # type: ignore[operator]
    assert r4["associated_endpoints"] == [{"url": URL, "capabilities": ["smart-app-state"]}]
    assert "smart-app-state" not in r5["capabilities"]  # type: ignore[operator]
    assert "associated_endpoints" not in r5
    assert all("smart_app_state_endpoint" not in d for d in docs.values())


def test_enabled_under_the_fhir_base() -> None:
    docs = documents(AppStateSettings(enabled=True))
    for doc in docs.values():
        assert "smart-app-state" in doc["capabilities"]  # type: ignore[operator]
        assert "associated_endpoints" not in doc


def test_disabled_advertises_nothing() -> None:
    for doc in documents(AppStateSettings(url=URL)).values():
        assert "smart-app-state" not in doc["capabilities"]  # type: ignore[operator]
        assert "associated_endpoints" not in doc


def test_configured_associated_endpoints_are_kept_and_merged() -> None:
    other = AssociatedEndpoint(url="https://bulk.example.org/fhir", capabilities=("x-bulk",))
    same = AssociatedEndpoint(url=URL, capabilities=("x-extra",))
    endpoints = (
        FhirEndpointSettings(base_url=R4, associated_endpoints=(other, same)),
        FhirEndpointSettings(base_url=R5, associated_endpoints=(other,)),
    )
    docs = documents(AppStateSettings(enabled=True, url=URL), endpoints=endpoints)
    assert docs[R4]["associated_endpoints"] == [
        {"url": "https://bulk.example.org/fhir", "capabilities": ["x-bulk"]},
        {"url": URL, "capabilities": ["smart-app-state", "x-extra"]},
    ]
    assert docs[R5]["associated_endpoints"] == [
        {"url": "https://bulk.example.org/fhir", "capabilities": ["x-bulk"]},
        {"url": URL, "capabilities": ["smart-app-state"]},
    ]
