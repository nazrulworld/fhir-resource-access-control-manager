"""Default guard policies fail closed (research R10)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from fracm.config import GuardEndpoint
from fracm.guard.policies import ALLOW, REFUSE, AllowAll, PolicyDecision, RefuseAll
from fracm.guard.request import parse_fhir_request
from fracm.guard.validation import ValidatedToken
from fracm.scopes import parse_scopes

pytestmark = pytest.mark.anyio
REQUEST = parse_fhir_request(
    "POST", "/r4/$export", "", endpoint=GuardEndpoint(base_url="https://ehr.example.org/r4")
)
TOKEN = ValidatedToken(
    client_id="svc",
    scopes=parse_scopes("system/*.rs"),
    subject="svc",
    audience="https://ehr.example.org/r4",
    expires_at=datetime(2026, 12, 3, tzinfo=UTC),
)


async def test_defaults() -> None:
    assert await RefuseAll().decide(REQUEST, TOKEN) == REFUSE
    assert await AllowAll().decide(REQUEST, TOKEN) == ALLOW
    assert not REFUSE.allowed
    assert ALLOW.allowed
    assert PolicyDecision(allowed=True).required == ()
