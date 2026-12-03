from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime

import pytest

from fracm.authz import AuthenticatedUser, ConsentOutcome, DefaultConsentPolicy
from fracm.clients import validate_client
from fracm.scopes import parse_scopes
from tests.support.authz import Harness, make_harness
from tests.support.clients import public_draft, registry_settings

pytestmark = pytest.mark.anyio
NOW = datetime(2026, 12, 3, tzinfo=UTC)
USER = AuthenticatedUser("u1", NOW, "U")
REQUEST = parse_scopes("launch/patient patient/Observation.rs")


def client(pre_authorized: bool = False) -> object:
    built = validate_client(public_draft(), registry_settings(), now=NOW)
    return replace(built, pre_authorized=pre_authorized)


@pytest.mark.parametrize(
    ("pre", "remembered", "outcome"),
    [
        (True, None, ConsentOutcome.APPROVE),
        (False, "launch/patient patient/*.rs", ConsentOutcome.APPROVE),
        (False, "launch/patient", ConsentOutcome.ASK),
        (False, None, ConsentOutcome.ASK),
    ],
)
async def test_default_policy(pre: bool, remembered: str | None, outcome: ConsentOutcome) -> None:
    decision = await DefaultConsentPolicy().decide(
        user=USER,
        client=client(pre),  # type: ignore[arg-type]
        scopes=REQUEST,
        remembered=None if remembered is None else parse_scopes(remembered),
    )
    assert decision.outcome is outcome


async def test_empty_request_is_never_auto_approved_by_memory() -> None:
    decision = await DefaultConsentPolicy().decide(
        user=USER,
        client=client(),  # type: ignore[arg-type]
        scopes=parse_scopes(""),
        remembered=parse_scopes("patient/*.rs"),
    )
    assert decision.outcome is ConsentOutcome.ASK


@pytest.fixture
async def h() -> Harness:
    return await make_harness()


async def test_remember_revoke_and_expiry(h: Harness) -> None:
    consents = h.authz.consents
    await consents.remember("u1", "app", REQUEST)
    await consents.remember("u1", "other", REQUEST)
    assert await consents.remembered("u1", "app") == REQUEST
    assert await consents.revoke("u1", "app") == 1
    assert await consents.remembered("u1", "app") is None
    h.clock.advance(days=90)
    assert await consents.remembered("u1", "other") is None
    assert await consents.revoke("u1") == 1
