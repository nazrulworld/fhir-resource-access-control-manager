"""App State settings (feature 006, experimental; data-model.md §4)."""

from __future__ import annotations

from datetime import timedelta

import pytest
from pydantic import ValidationError

from fracm.config import (
    APP_STATE_SUBJECT_TYPES,
    AppStateSettings,
    AuthorizationServerSettings,
    ConfigurationError,
    FhirEndpointSettings,
)

AUTH = "https://auth.example.org"
R4 = "https://ehr.example.org/r4"
R5 = "https://ehr.example.org/r5"
APP_STATE_URL = "https://ehr.example.org/appstate"


def server(app_state: AppStateSettings, **overrides: object) -> AuthorizationServerSettings:
    data: dict[str, object] = {
        "token_endpoint": f"{AUTH}/token",
        "capabilities": frozenset({"client-public"}),
        "endpoints": (FhirEndpointSettings(base_url=R4), FhirEndpointSettings(base_url=R5)),
        "app_state": app_state,
    }
    data.update(overrides)
    return AuthorizationServerSettings.model_validate(data)


def test_defaults() -> None:
    s = AppStateSettings()
    assert not s.enabled
    assert s.url is None
    assert s.fhir_base_urls == ()
    assert s.max_body_bytes == 256 * 1024
    assert s.max_records_per_subject == 100
    assert s.max_global_records == 100
    assert s.subject_types == APP_STATE_SUBJECT_TYPES
    assert s.extension_value_types == {"valueString"}
    assert s.retention_grace == timedelta(days=30)
    assert "experimental" in (AppStateSettings.__doc__ or "").lower()


@pytest.mark.parametrize(
    "overrides",
    [
        {"max_body_bytes": 256 * 1024 - 1},
        {"max_records_per_subject": 0},
        {"max_global_records": 0},
    ],
)
def test_lower_bounds(overrides: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        AppStateSettings.model_validate(overrides)


def test_limits_can_be_raised() -> None:
    s = AppStateSettings(
        max_body_bytes=1024 * 1024, max_records_per_subject=1, max_global_records=1
    )
    assert s.max_body_bytes == 1024 * 1024


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"subject_types": frozenset({"Patient"})}, "subject_types must include"),
        ({"extension_value_types": frozenset({"valueCode"})}, "must include valueString"),
        (
            {"extension_value_types": frozenset({"valueString", "url"})},
            "not value elements",
        ),
        ({"retention_grace": timedelta(seconds=-1)}, "must not be negative"),
    ],
)
def test_rules(overrides: dict[str, object], message: str) -> None:
    with pytest.raises(ConfigurationError, match=message):
        AppStateSettings.model_validate(overrides)


def test_broader_sets_are_allowed() -> None:
    s = AppStateSettings(
        subject_types=APP_STATE_SUBJECT_TYPES | {"Device"},
        extension_value_types=frozenset({"valueString", "valueBoolean"}),
        retention_grace=timedelta(0),
    )
    assert "Device" in s.subject_types


def test_disabled_serves_nothing() -> None:
    s = server(AppStateSettings())
    assert s.app_state_bases == ()
    assert all("smart-app-state" not in s.effective_capabilities(e) for e in s.endpoints)


def test_enabled_serves_every_endpoint_by_default() -> None:
    s = server(AppStateSettings(enabled=True, url=APP_STATE_URL))
    assert s.app_state_bases == (R4, R5)
    assert all("smart-app-state" in s.effective_capabilities(e) for e in s.endpoints)
    assert all("smart-app-state" not in s.configured_capabilities(e) for e in s.endpoints)


def test_enabled_for_some_endpoints() -> None:
    s = server(AppStateSettings(enabled=True, fhir_base_urls=(R5 + "/",)))
    assert s.app_state_bases == (R5,)
    r4, r5 = s.endpoints
    assert not s.serves_app_state(r4)
    assert s.serves_app_state(r5)


def test_unknown_fhir_base_is_refused() -> None:
    with pytest.raises(ConfigurationError, match="unknown endpoint"):
        server(AppStateSettings(enabled=True, fhir_base_urls=("https://other.example.org/r4",)))


def test_url_must_be_https() -> None:
    with pytest.raises(ConfigurationError, match=r"app_state\.url"):
        server(AppStateSettings(enabled=True, url="http://ehr.example.org/appstate"))
    allowed = server(
        AppStateSettings(enabled=True, url="http://localhost:8000/appstate"),
        allow_http_loopback=True,
        token_endpoint="http://localhost:8000/token",
        endpoints=(FhirEndpointSettings(base_url="http://localhost:8000/fhir"),),
    )
    assert allowed.app_state.url == "http://localhost:8000/appstate"


def test_capability_may_still_be_listed_for_an_external_app_state_server() -> None:
    """A deployment whose App State runs elsewhere lists the capability itself (feature 002)."""
    caps = frozenset({"client-public", "smart-app-state"})
    external = server(AppStateSettings(), capabilities=caps)
    assert all("smart-app-state" in external.effective_capabilities(e) for e in external.endpoints)
    assert external.app_state_bases == ()
    listed = server(AppStateSettings(enabled=True), capabilities=caps)
    assert all("smart-app-state" in listed.effective_capabilities(e) for e in listed.endpoints)
