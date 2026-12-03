"""Response and request models of the administrative API (contracts/http-api.md §2).

Client bodies use RFC 7591 field names (contracts/client-metadata.md). Unknown metadata fields
are allowed and echoed back, so the client models accept extra fields.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, JsonValue

__all__ = [
    "AdminPrincipal",
    "ClientCreated",
    "ClientPage",
    "ClientView",
    "InitialAccessTokenCreate",
    "InitialAccessTokenIssued",
    "InitialAccessTokenView",
    "RotateSecretRequest",
    "RotateSecretResponse",
]


@dataclass(frozen=True, slots=True)
class AdminPrincipal:
    """The authenticated administrator, as returned by the integrator's authorizer."""

    id: str
    """A stable identifier, recorded as ``actor`` in lifecycle events."""


class ClientView(BaseModel):
    """A registered client. Secrets and verifiers are never included."""

    model_config = ConfigDict(extra="allow")

    client_id: str
    client_type: str
    token_endpoint_auth_method: str
    grant_types: list[str]
    scope: str
    status: str
    origin: str
    created_at: datetime
    updated_at: datetime
    version: int
    redirect_uris: list[str] | None = None
    jwks_uri: str | None = None
    jwks: dict[str, JsonValue] | None = None
    client_name: str | None = None
    fracm_pre_authorized: bool = False
    fhir_audiences: list[str] | None = None


class ClientCreated(ClientView):
    """The creation response. ``client_secret`` is present once, for symmetric clients."""

    client_secret: str | None = None


class ClientPage(BaseModel):
    """One page of clients."""

    items: list[ClientView]
    next_cursor: str | None


class RotateSecretRequest(BaseModel):
    """Optional grace period during which the previous secret keeps working."""

    model_config = ConfigDict(extra="forbid")

    grace_period_seconds: int = Field(default=0, ge=0, le=604800)


class RotateSecretResponse(BaseModel):
    """A new secret, returned once."""

    client_secret: str
    client_secret_expires_at: int
    """Expiry as seconds since the epoch. 0 means it never expires (RFC 7591 §3.2.1)."""


class InitialAccessTokenCreate(BaseModel):
    """Request to issue an initial access token (FR-024a)."""

    model_config = ConfigDict(extra="forbid")

    expires_in: int = Field(gt=0, le=31536000)
    """Lifetime in seconds (at most one year)."""
    max_uses: int = Field(default=1, ge=1)
    profile: str = "default"
    description: str | None = Field(default=None, max_length=500)


class InitialAccessTokenView(BaseModel):
    """An initial access token without its value."""

    id: UUID
    profile: str
    max_uses: int
    uses: int
    expires_at: datetime
    created_at: datetime
    description: str | None
    revoked_at: datetime | None
    created_by: str | None


class InitialAccessTokenIssued(InitialAccessTokenView):
    """The issuing response. ``token`` is shown once and never stored in clear."""

    token: str
