"""Refresh-token families: issuance rules, lifetimes and errors (FR-018a-e)."""

from __future__ import annotations

import secrets
from datetime import timedelta
from typing import TYPE_CHECKING

from fracm.clients.secrets import token_digest
from fracm.config.capabilities import Capability
from fracm.errors import FracmError
from fracm.scopes import RefreshScopeName
from fracm.storage.records import RefreshTokenRecord

if TYPE_CHECKING:
    from datetime import datetime
    from uuid import UUID

    from fracm.config import AuthorizationServerSettings
    from fracm.scopes import ScopeSet
    from fracm.storage.records import AuthSession, RefreshKind

__all__ = ["RefreshError", "new_refresh_token", "refresh_kind", "refresh_lifetimes"]


class RefreshError(FracmError):
    """A refresh request failed. ``error`` is ``invalid_grant`` or ``invalid_scope``."""

    def __init__(self, error: str, description: str) -> None:
        super().__init__(f"{error}: {description}")
        self.error = error
        self.description = description


def refresh_kind(
    scopes: ScopeSet, *, settings: AuthorizationServerSettings, aud: str
) -> RefreshKind | None:
    """Return the kind of refresh token to issue, if any.

    ``offline_access`` needs the ``permission-offline`` capability of the FHIR endpoint and
    ``online_access`` needs ``permission-online``. Offline wins when both are granted.
    """
    endpoint = settings.endpoint_for(aud)
    capabilities = settings.effective_capabilities(endpoint) if endpoint else frozenset[str]()
    if (
        scopes.has_refresh(RefreshScopeName.OFFLINE)
        and Capability.PERMISSION_OFFLINE in capabilities
    ):
        return "offline"
    if scopes.has_refresh(RefreshScopeName.ONLINE) and Capability.PERMISSION_ONLINE in capabilities:
        return "online"
    return None


def refresh_lifetimes(
    kind: RefreshKind,
    *,
    settings: AuthorizationServerSettings,
    now: datetime,
    session: AuthSession | None,
) -> tuple[datetime, timedelta]:
    """Return the family's absolute expiry and each token's idle lifetime.

    Offline grants use ``TokenSettings.offline_refresh_lifetime`` / ``offline_refresh_idle``.
    Online grants end with the session: its absolute expiry and idle timeout.
    """
    if kind == "offline" or session is None:
        tokens = settings.tokens
        return (
            now + timedelta(seconds=tokens.offline_refresh_lifetime),
            timedelta(seconds=tokens.offline_refresh_idle),
        )
    return session.expires_at, timedelta(seconds=settings.session.idle_timeout)


def new_refresh_token(
    family_id: UUID, *, now: datetime, idle: timedelta, absolute_expires_at: datetime
) -> tuple[str, RefreshTokenRecord]:
    """Return a new refresh token value and its stored record (digest only)."""
    value = secrets.token_urlsafe(32)
    record = RefreshTokenRecord(
        token_digest=token_digest(value),
        family_id=family_id,
        issued_at=now,
        idle_expires_at=min(now + idle, absolute_expires_at),
    )
    return value, record
