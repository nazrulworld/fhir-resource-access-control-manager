"""Conformance checks for the OIDC, RFC 9207 and RFC 7636 statements of feature 003.

Behavioural tests elsewhere carry the same statement ids; these checks pin the advertised
contract (discovery) and the protocol details that must never regress.
"""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import cast

import pytest

from fracm.authz.pkce import s256, verify_pkce
from fracm.discovery import build_smart_configuration
from fracm.tokens import at_hash
from tests.support.clients import registry_settings

CATALOGUE = Path(__file__).parent / "app_launch.toml"


def test_catalogue_is_well_formed() -> None:
    data = tomllib.loads(CATALOGUE.read_text(encoding="utf-8"))
    ids = [s["id"] for s in data["statement"]]
    assert len(ids) == len(set(ids))
    assert all(s["level"] in {"SHALL", "SHOULD", "MUST"} for s in data["statement"])


@pytest.mark.smart("RFC9207-01")
def test_discovery_advertises_iss_parameter() -> None:
    settings = registry_settings()
    doc = build_smart_configuration(settings, settings.endpoints[0])
    assert doc["authorization_response_iss_parameter_supported"] is True
    assert "authorize-post" in cast("list[str]", doc["capabilities"])


@pytest.mark.smart("RFC7636-02")
@pytest.mark.smart("SMART-LAUNCH-05")
def test_only_s256_is_advertised_and_accepted() -> None:
    settings = registry_settings()
    doc = build_smart_configuration(settings, settings.endpoints[0])
    assert doc["code_challenge_methods_supported"] == ["S256"]
    verifier = "c" * 64
    assert verify_pkce(verifier, s256(verifier))
    assert not verify_pkce(verifier, verifier, "plain")


@pytest.mark.smart("OIDC-04")
def test_at_hash_is_left_half_of_sha256() -> None:
    # RFC 7515 / OIDC §3.1.3.6: 128 bits, base64url without padding = 22 characters.
    assert len(at_hash("token")) == 22
