from __future__ import annotations

import pytest

from fracm.config import (
    CLIENT_CAPABILITIES,
    EXPERIMENTAL_CAPABILITIES,
    LAUNCH_CAPABILITIES,
    Capability,
    is_absolute_uri,
    parse_capability,
)

EXPECTED = {
    "launch-ehr",
    "launch-standalone",
    "authorize-post",
    "client-public",
    "client-confidential-symmetric",
    "client-confidential-asymmetric",
    "sso-openid-connect",
    "context-banner",
    "context-style",
    "context-ehr-patient",
    "context-ehr-encounter",
    "context-standalone-patient",
    "context-standalone-encounter",
    "permission-offline",
    "permission-online",
    "permission-patient",
    "permission-user",
    "permission-v1",
    "permission-v2",
    "smart-app-state",
}


@pytest.mark.smart("SMART-CONF-11")
def test_capability_values_are_pinned() -> None:
    assert {c.value for c in Capability} == EXPECTED
    assert len(EXPECTED) == 20


def test_groups() -> None:
    assert Capability.CLIENT_PUBLIC in CLIENT_CAPABILITIES
    assert {Capability.LAUNCH_EHR, Capability.LAUNCH_STANDALONE} == LAUNCH_CAPABILITIES
    assert Capability.SMART_APP_STATE in EXPERIMENTAL_CAPABILITIES


@pytest.mark.smart("SMART-CONF-11")
def test_parse_capability() -> None:
    assert parse_capability("launch-ehr") is Capability.LAUNCH_EHR
    assert parse_capability("https://example.org/cap") == "https://example.org/cap"
    assert parse_capability("urn:example:cap") == "urn:example:cap"
    with pytest.raises(ValueError, match="absolute URIs"):
        parse_capability("my-cap")


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("https://a.org/x", True),
        ("urn:x:y", True),
        ("urn:", False),
        ("mailto", False),
        ("a:b", False),
    ],
)
def test_is_absolute_uri(value: str, expected: bool) -> None:
    assert is_absolute_uri(value) is expected
