"""Stored records for the authorization server (data-model.md §3).

Every credential is represented only by its SHA-256 digest. JSON columns hold plain
JSON-compatible data, so the records do not depend on higher layers.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Generic, Literal, TypeVar

if TYPE_CHECKING:
    from datetime import datetime
    from uuid import UUID

    from pydantic import JsonValue

__all__ = [
    "AccessTokenRecord",
    "AtomicResult",
    "AuthSession",
    "AuthorizationCodeRecord",
    "ConsentRecord",
    "KeyStatus",
    "LaunchRecord",
    "RefreshFamily",
    "RefreshKind",
    "RefreshTokenRecord",
    "ResourceServerRecord",
    "ResourceServerState",
    "StoredSigningKey",
    "TransactionRecord",
    "TransactionStatus",
]

T = TypeVar("T")

KeyStatus = Literal["next", "active", "retiring", "retired"]
TransactionStatus = Literal["pending", "authenticated", "context-ready", "completed", "denied"]
RefreshKind = Literal["offline", "online"]
ResourceServerState = Literal["active", "disabled"]


def _no_json() -> dict[str, JsonValue]:
    return {}


@dataclass(frozen=True, slots=True)
class AtomicResult(Generic[T]):
    """The outcome of a single-use operation (consume, redeem, rotate).

    ``replay`` means the item exists but was already used. ``record`` is then the stored item,
    so the caller can revoke what was derived from it.
    """

    status: Literal["ok", "replay", "not-found"]
    record: T | None = None


@dataclass(frozen=True, slots=True)
class StoredSigningKey:
    """A signing key pair with its private key encrypted at rest."""

    kid: str
    alg: str
    status: KeyStatus
    public_jwk: dict[str, JsonValue]
    encrypted_private_key: bytes
    nonce: bytes
    master_key_id: str
    created_at: datetime
    activated_at: datetime | None = None
    demoted_at: datetime | None = None
    retire_after: datetime | None = None


@dataclass(frozen=True, slots=True)
class AuthSession:
    """A signed-in user's authorization session."""

    id: UUID
    session_digest: bytes
    user_id: str
    auth_time: datetime
    amr: tuple[str, ...]
    created_at: datetime
    last_seen: datetime
    idle_expires_at: datetime
    expires_at: datetime
    ended_at: datetime | None = None

    def is_active(self, now: datetime) -> bool:
        """Return whether the session is neither ended nor expired."""
        return self.ended_at is None and self.idle_expires_at > now and self.expires_at > now


@dataclass(frozen=True, slots=True)
class TransactionRecord:
    """One in-progress authorization."""

    id: UUID
    browser_digest: bytes
    client_id: str
    request: dict[str, JsonValue]
    status: TransactionStatus
    created_at: datetime
    expires_at: datetime
    granted_scopes: str | None = None
    context: dict[str, JsonValue] | None = None
    user_id: str | None = None
    session_id: UUID | None = None


@dataclass(frozen=True, slots=True)
class LaunchRecord:
    """An EHR-created launch (single-use, expiring, client-bound)."""

    id: UUID
    launch_digest: bytes
    client_id: str
    context: dict[str, JsonValue]
    created_at: datetime
    expires_at: datetime
    user_id: str | None = None
    used_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class AuthorizationCodeRecord:
    """An issued authorization code and everything it is bound to (FR-013)."""

    id: UUID
    code_digest: bytes
    client_id: str
    redirect_uri: str
    code_challenge: str
    aud: str
    scopes: str
    context: dict[str, JsonValue]
    user_id: str
    session_id: UUID
    auth_time: datetime
    created_at: datetime
    expires_at: datetime
    requested_syntax: str | None = None
    nonce: str | None = None
    used_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class AccessTokenRecord:
    """Metadata of an issued access token. The token itself is never stored."""

    jti: str
    client_id: str
    aud: str
    scopes: str
    issued_at: datetime
    expires_at: datetime
    user_id: str | None = None
    context: dict[str, JsonValue] = field(default_factory=_no_json)
    revoked_at: datetime | None = None
    code_id: UUID | None = None
    refresh_family_id: UUID | None = None


@dataclass(frozen=True, slots=True)
class RefreshFamily:
    """A chain of rotated refresh tokens sharing one grant."""

    id: UUID
    client_id: str
    user_id: str
    aud: str
    scopes: str
    kind: RefreshKind
    code_id: UUID
    auth_time: datetime
    created_at: datetime
    absolute_expires_at: datetime
    context: dict[str, JsonValue] = field(default_factory=_no_json)
    requested_syntax: str | None = None
    session_id: UUID | None = None
    nonce: str | None = None
    revoked_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class RefreshTokenRecord:
    """One refresh token of a family."""

    token_digest: bytes
    family_id: UUID
    issued_at: datetime
    idle_expires_at: datetime
    rotated_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class ConsentRecord:
    """A remembered approval for one user and client."""

    user_id: str
    client_id: str
    scopes: str
    granted_at: datetime
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class ResourceServerRecord:
    """A registered resource server (feature 004, data-model.md §2).

    Credentials are represented only by their SHA-256 digests. ``previous_digest`` is accepted
    while ``now < previous_valid_until`` (rotation grace).
    """

    id: str
    name: str
    fhir_base_urls: frozenset[str]
    status: ResourceServerState
    credential_digest: bytes = field(repr=False)
    created_at: datetime
    updated_at: datetime
    version: int
    previous_digest: bytes | None = field(default=None, repr=False)
    previous_valid_until: datetime | None = None
