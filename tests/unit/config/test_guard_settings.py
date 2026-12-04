"""Guard settings (feature 005, data-model.md §1)."""

from __future__ import annotations

import pytest
from pydantic import SecretStr, ValidationError

from fracm.config import ConfigurationError, GuardEndpoint, GuardSettings
from fracm.fhir import FhirVersion

AUTH = "https://auth.example.org"
R4 = "https://ehr.example.org/r4"


def settings(**overrides: object) -> GuardSettings:
    data: dict[str, object] = {
        "issuer": AUTH,
        "endpoints": (GuardEndpoint(base_url=R4),),
        "validation": "in-process",
    }
    data.update(overrides)
    return GuardSettings.model_validate(data)


def test_defaults() -> None:
    s = settings()
    assert s.introspection_cache_seconds == 0
    assert s.leeway_seconds == 0
    assert s.timeout_seconds == 2.0
    assert s.max_body_bytes == 10 * 1024 * 1024
    assert not s.allow_query_token
    assert not s.allow_form_token
    assert s.endpoints[0].fhir_version is FhirVersion.R4


def test_validation_has_no_default() -> None:
    with pytest.raises(ValidationError):
        GuardSettings.model_validate({"issuer": AUTH, "endpoints": (GuardEndpoint(base_url=R4),)})
    with pytest.raises(ValidationError):
        settings(validation="trust-me")


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("introspection_cache_seconds", -1),
        ("introspection_cache_seconds", 61),
        ("leeway_seconds", -1),
        ("leeway_seconds", 61),
        ("timeout_seconds", 0),
        ("timeout_seconds", 30.5),
        ("max_body_bytes", 1023),
        ("endpoints", ()),
    ],
)
def test_bounds(field: str, value: object) -> None:
    with pytest.raises(ValidationError):
        settings(**{field: value})


def test_bounds_inclusive() -> None:
    s = settings(introspection_cache_seconds=60, leeway_seconds=60, timeout_seconds=30)
    assert (s.introspection_cache_seconds, s.leeway_seconds, s.timeout_seconds) == (60, 60, 30)
    assert settings(max_body_bytes=1024).max_body_bytes == 1024


def test_introspection_requires_endpoint_and_credential() -> None:
    with pytest.raises(ConfigurationError) as caught:
        settings(validation="introspection")
    assert any("introspection_endpoint" in p for p in caught.value.problems)
    assert any("resource_server_credential" in p for p in caught.value.problems)
    ok = settings(
        validation="introspection",
        introspection_endpoint=f"{AUTH}/introspect",
        resource_server_credential=SecretStr("frs_x"),
    )
    assert ok.resource_server_credential is not None


def test_urls_and_duplicates() -> None:
    with pytest.raises(ConfigurationError, match="https"):
        settings(issuer="http://auth.example.org")
    with pytest.raises(ConfigurationError, match="jwks_uri"):
        settings(jwks_uri="http://keys.example.org/jwks")
    with pytest.raises(ConfigurationError, match="duplicate"):
        settings(endpoints=(GuardEndpoint(base_url=R4), GuardEndpoint(base_url=R4 + "/")))
    loopback = settings(
        issuer="http://localhost:8000",
        endpoints=(GuardEndpoint(base_url="http://localhost:8000/fhir"),),
        allow_http_loopback=True,
    )
    assert loopback.endpoints[0].base_url == "http://localhost:8000/fhir"


def test_endpoint_for_path_prefers_the_longest_base() -> None:
    nested = settings(
        endpoints=(
            GuardEndpoint(base_url="https://ehr.example.org/fhir"),
            GuardEndpoint(base_url="https://ehr.example.org/fhir/r5", fhir_version=FhirVersion.R5),
        )
    )
    assert nested.endpoint_for_path("/fhir/Observation") is nested.endpoints[0]
    assert nested.endpoint_for_path("/fhir/r5/Observation") is nested.endpoints[1]
    assert nested.endpoint_for_path("/fhir") is nested.endpoints[0]
    assert nested.endpoint_for_path("/fhirx/Observation") is None
    assert nested.endpoint_for_path("/other") is None
    root = settings(endpoints=(GuardEndpoint(base_url="https://ehr.example.org"),))
    assert root.endpoint_for_path("/Observation") is root.endpoints[0]
    assert root.endpoints[0].path == ""


@pytest.mark.parametrize("path", ["", "/Basic", "Basic/", "a//b", "../Basic", "./Basic", "B%61sic"])
def test_excluded_paths_must_be_plain_relative_paths(path: str) -> None:
    with pytest.raises(ValidationError):
        GuardEndpoint(base_url=R4, excluded_paths=(path,))


def test_excluded_paths_match_whole_segments() -> None:
    e = GuardEndpoint(base_url=R4, excluded_paths=("Basic", "x/y"))
    assert e.excludes("/r4/Basic")
    assert e.excludes("/r4/Basic/1/_history/2")
    assert e.excludes("/r4/x/y/z")
    assert not e.excludes("/r4/BasicX")
    assert not e.excludes("/r4/x")
    assert not GuardEndpoint(base_url=R4).excludes("/r4/Basic")


@pytest.mark.parametrize(
    "path",
    [
        "/r4/Basic/../Patient/p2",
        "/r4/Basic/%2e%2e/Patient/p2",
        "/r4/Basic/%2E%2E/Patient/p2",
        "/r4/Basic/./x",
        "/r4/Basic//x",
        "/r4/Basic/a%2Fb",
    ],
)
def test_excluded_paths_never_skip_the_guard_for_relative_segments(path: str) -> None:
    assert not GuardEndpoint(base_url=R4, excluded_paths=("Basic",)).excludes(path)


def test_excluded_paths_apply_only_under_the_base() -> None:
    e = GuardEndpoint(base_url=R4, excluded_paths=("Basic",))
    assert not e.excludes("/r5/Basic")
    assert not e.excludes("/r4Basic")
