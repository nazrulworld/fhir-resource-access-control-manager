"""Brand settings and seed validation (feature 008 T011, T020; FR-028; data-model.md §5)."""

from __future__ import annotations

from datetime import timedelta

import pytest

from fracm.config import AuthorizationServerSettings, BrandSettings, ConfigurationError
from tests.support.brands import BASE, FHIR_R4, brand_settings, deep, good_health_seed


def test_defaults() -> None:
    brands = BrandSettings()
    assert not brands.enabled
    assert brands.base_url is None
    assert brands.max_age is None
    assert brands.refresh_interval == timedelta(seconds=300)
    assert brands.revision_check_interval == timedelta(seconds=1)
    assert brands.published_statuses == frozenset({"active"})
    assert brands.seed is None


def test_seconds_are_accepted_for_intervals() -> None:
    brands = BrandSettings.model_validate({"refresh_interval": 60, "revision_check_interval": 0})
    assert brands.refresh_interval == timedelta(seconds=60)
    assert brands.revision_check_interval == timedelta(0)


@pytest.mark.parametrize(
    ("data", "problem"),
    [
        ({"refresh_interval": 9}, "brands.refresh_interval must be at least 10 seconds"),
        ({"revision_check_interval": 61}, "between 0 and 60 seconds"),
        ({"revision_check_interval": -1}, "between 0 and 60 seconds"),
        ({"published_statuses": ["inactive"]}, "must include 'active'"),
        ({"published_statuses": ["active", "gone"]}, "unknown statuses ['gone']"),
        ({"enabled": True}, "brands.enabled requires brands.base_url"),
    ],
)
def test_bounds(data: dict[str, object], problem: str) -> None:
    with pytest.raises(ConfigurationError) as exc:
        BrandSettings.model_validate(data)
    assert any(problem in p for p in exc.value.problems)


def test_max_age_must_not_be_negative() -> None:
    with pytest.raises(ValueError, match="max_age"):
        BrandSettings(max_age=-1)


def test_valid_seed_builds() -> None:
    settings = brand_settings()
    assert settings.brands.seed is not None
    assert settings.brands.base_url == BASE


def test_base_url_must_be_https_unless_loopback_is_allowed() -> None:
    with pytest.raises(ConfigurationError) as exc:
        brand_settings(base_url="http://localhost:8000/brands")
    assert any("brands.base_url must be an absolute https URL" in p for p in exc.value.problems)
    settings = AuthorizationServerSettings.model_validate(
        {
            "token_endpoint": "http://localhost:8000/token",
            "capabilities": {"client-public"},
            "allow_http_loopback": True,
            "endpoints": [{"base_url": "http://localhost:8000/fhir"}],
            "brands": {"enabled": True, "base_url": "http://localhost:8000/brands"},
        }
    )
    assert settings.brands.enabled


def test_seed_shape_errors_are_configuration_errors() -> None:
    seed = deep(good_health_seed())
    seed["bundles"][0]["brands"][0]["colour"] = "red"
    with pytest.raises(ConfigurationError) as exc:
        brand_settings(seed=seed)
    assert exc.value.problems == (
        "brands.seed /bundles/good-health/brands/gh/colour: json-invalid",
    )


def test_seed_rule_errors_are_all_reported() -> None:
    seed = deep(good_health_seed())
    seed["links"][0]["identifier"]["value"] = "https://nobody.example.org"
    seed["bundles"][0]["endpoints"][0]["served_base_url"] = "https://unknown.example.org/fhir"
    with pytest.raises(ConfigurationError) as exc:
        brand_settings(seed=seed)
    problems = exc.value.problems
    link = "/links/" + FHIR_R4.replace("/", "~1")
    assert f"brands.seed {link}/identifier: link-identifier-unmatched" in problems
    assert f"brands.seed {link}: link-endpoint-absent" in problems
    assert (
        "brands.seed /bundles/good-health/endpoints/gh-r4/served_base_url: endpoint-served-unknown"
        in problems
    )
    assert all("goodhealth" not in p for p in problems)


def test_seed_link_to_an_endpoint_with_static_brand_fields_is_refused() -> None:
    with pytest.raises(ConfigurationError) as exc:
        brand_settings(
            endpoints=[
                {
                    "base_url": FHIR_R4,
                    "user_access_brand_bundle": "https://elsewhere.example.org/b.json",
                }
            ]
        )
    assert any("link-external-conflict" in p for p in exc.value.problems)


def test_seed_is_not_checked_while_disabled() -> None:
    seed = deep(good_health_seed())
    seed["bundles"][0]["brands"][0]["colour"] = "red"
    settings = brand_settings(seed=seed, enabled=False)
    assert not settings.brands.enabled
