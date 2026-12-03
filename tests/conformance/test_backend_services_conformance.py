"""Conformance checks for the backend-services, introspection and revocation statements (004).

Behavioural tests in ``tests/e2e`` and ``tests/unit`` carry the statement ids; these checks pin
the catalogue itself and protocol details that must never regress.
"""

from __future__ import annotations

import tomllib
from datetime import UTC, datetime
from pathlib import Path

import pytest

from fracm.clients import ClientValidationCode, ClientValidationError, validate_client
from tests.support.clients import public_draft, registry_settings

CATALOGUE = Path(__file__).parent / "backend_services.toml"


def test_catalogue_is_well_formed() -> None:
    data = tomllib.loads(CATALOGUE.read_text(encoding="utf-8"))
    assert data["feature"] == "004-backend-services-introspection"
    ids = [s["id"] for s in data["statement"]]
    assert len(ids) == len(set(ids))
    assert all(s["level"] in {"SHALL", "SHOULD", "MUST"} for s in data["statement"])
    assert all(s["text"] and s["section"] for s in data["statement"])


@pytest.mark.smart("SMART-BACKEND-12")
def test_registration_rejects_backend_services_without_a_public_key() -> None:
    """FR-002: a client_credentials client must use asymmetric authentication."""
    draft = public_draft(grant_types=("client_credentials",), redirect_uris=())
    with pytest.raises(ClientValidationError) as caught:
        validate_client(draft, registry_settings(), now=datetime.now(UTC))
    assert ClientValidationCode.BACKEND_REQUIRES_ASYMMETRIC in {i.code for i in caught.value.issues}
