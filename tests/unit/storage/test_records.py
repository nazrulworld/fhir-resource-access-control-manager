from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from fracm.storage.records import AccessTokenRecord, AtomicResult, AuthSession, RefreshFamily

NOW = datetime(2026, 12, 3, tzinfo=UTC)


def test_record_defaults() -> None:
    token = AccessTokenRecord("j", "app", "https://fhir", "patient/*.rs", NOW, NOW)
    assert token.context == {}
    assert token.revoked_at is None
    family = RefreshFamily(uuid4(), "app", "u", "aud", "s", "offline", uuid4(), NOW, NOW, NOW)
    assert family.context == {}
    assert AtomicResult[int]("not-found").record is None


def test_session_activity() -> None:
    session = AuthSession(
        id=uuid4(),
        session_digest=b"d",
        user_id="u",
        auth_time=NOW,
        amr=(),
        created_at=NOW,
        last_seen=NOW,
        idle_expires_at=NOW + timedelta(minutes=30),
        expires_at=NOW + timedelta(hours=12),
    )
    assert session.is_active(NOW)
    assert not session.is_active(NOW + timedelta(minutes=30))
