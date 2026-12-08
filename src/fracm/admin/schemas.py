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
    "BrandBundleIn",
    "BrandBundleView",
    "BrandIn",
    "BrandPreview",
    "BrandView",
    "ClientCreated",
    "ClientPage",
    "ClientView",
    "EndpointIn",
    "EndpointView",
    "GrantRevokeRequest",
    "GrantRevokeResponse",
    "GrantViewModel",
    "InitialAccessTokenCreate",
    "InitialAccessTokenIssued",
    "InitialAccessTokenView",
    "LinkIn",
    "LinkView",
    "ResourceServerCreate",
    "ResourceServerIssued",
    "ResourceServerPatch",
    "ResourceServerView",
    "RotateCredentialRequest",
    "RotateCredentialResponse",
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
    fracm_app_state_trust: list[dict[str, JsonValue]] = Field(
        default_factory=list[dict[str, JsonValue]]
    )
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


# --- resource servers (feature 004, contracts/http-api.md "Resource servers") ------------------


class ResourceServerView(BaseModel):
    """A registered resource server. Credentials and digests are never included."""

    id: str
    name: str
    fhir_base_urls: list[str]
    status: str
    created_at: datetime
    updated_at: datetime
    previous_valid_until: datetime | None = None


class ResourceServerCreate(BaseModel):
    """Register a resource server bound to configured FHIR base URLs."""

    model_config = ConfigDict(extra="forbid")

    name: str
    fhir_base_urls: list[str]


class ResourceServerPatch(BaseModel):
    """Change the name or FHIR base URLs. ``If-Match`` is required."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = None
    fhir_base_urls: list[str] | None = None


class ResourceServerIssued(BaseModel):
    """A new resource server and its credential, which is returned only once."""

    resource_server: ResourceServerView
    credential: str


class RotateCredentialRequest(BaseModel):
    """How long the replaced credential keeps working (0 to 30 days, default 24 hours)."""

    model_config = ConfigDict(extra="forbid")

    grace_seconds: int = Field(default=86400, ge=0, le=2592000)


class RotateCredentialResponse(ResourceServerIssued):
    """A new credential, returned once, and the end of the previous one's grace period."""

    previous_valid_until: datetime | None


# --- grants (feature 004, contracts/http-api.md "Grants") ---------------------------------------


class GrantViewModel(BaseModel):
    """An active grant. Token values and digests are never included."""

    id: str
    kind: str
    client_id: str
    user_id: str | None
    aud: str
    scopes: str
    created_at: datetime
    expires_at: datetime


class GrantRevokeRequest(BaseModel):
    """Exactly one of: ``grant_id``; ``user_id`` (optionally with ``client_id``); ``client_id``."""

    model_config = ConfigDict(extra="forbid")

    grant_id: str | None = None
    user_id: str | None = None
    client_id: str | None = None


class GrantRevokeResponse(BaseModel):
    """How many grants were revoked."""

    revoked: int


# --- user-access brands (feature 008, contracts/admin-api.md "Representations") ----------------
# These models document the admin brand routes. Bodies are decoded by fracm.brands.codec, which
# rejects unknown fields and reports every problem with a JSON pointer.

_BRAND_IN = ConfigDict(extra="forbid")


class BrandBundleIn(BaseModel):
    """A Brand Bundle record."""

    model_config = _BRAND_IN

    id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{0,63}$")
    name: str = Field(min_length=1, max_length=200)
    url: str | None = None
    resource_base: str | None = None


class BrandBundleView(BrandBundleIn):
    """A Brand Bundle record with its resolved address, counts, version and timestamps."""

    changed_at: datetime
    brand_count: int
    endpoint_count: int
    version: int
    created_at: datetime
    updated_at: datetime


class _IdentifierIn(BaseModel):
    model_config = _BRAND_IN

    system: str | None = None
    value: str


class _AddressIn(BaseModel):
    model_config = _BRAND_IN

    lines: list[str] = Field(default_factory=list)
    city: str | None = None
    state: str | None = None
    postal_code: str | None = None
    country: str | None = None


class _LogoIn(BaseModel):
    model_config = _BRAND_IN

    url: str
    license_url: str | None = None


class _AbsentIn(BaseModel):
    model_config = _BRAND_IN

    absent: str = Field(description="asked-unknown or asked-declined")


class _PortalIn(BaseModel):
    model_config = _BRAND_IN

    name: str | _AbsentIn | None = None
    description: str | None = None
    url: str | _AbsentIn | None = None
    logo: _LogoIn | None = None
    endpoints: list[str]


class BrandIn(BaseModel):
    """A User Access Brand with its portals."""

    model_config = _BRAND_IN

    id: str
    status: str = "active"
    name: str
    aliases: list[str] = Field(default_factory=list)
    identifiers: list[_IdentifierIn] = Field(default_factory=list[_IdentifierIn])
    website: str | _AbsentIn
    addresses: list[_AddressIn] = Field(default_factory=list[_AddressIn])
    categories: list[str] = Field(default_factory=list)
    logo: _LogoIn | None = None
    related_bundles: list[str] = Field(default_factory=list)
    part_of: str | None = None
    portals: list[_PortalIn] = Field(default_factory=list[_PortalIn])
    extra_endpoints: list[str] = Field(default_factory=list)


class BrandView(BrandIn):
    """A stored brand with its version and timestamps."""

    version: int
    created_at: datetime
    updated_at: datetime


class EndpointIn(BaseModel):
    """A User Access Endpoint: served (``served_base_url``) or external (``address``)."""

    model_config = _BRAND_IN

    id: str
    status: str = "active"
    served_base_url: str | None = None
    address: str | None = None
    fhir_versions: list[str] = Field(default_factory=list)
    name: str | None = None
    configuration_urls: list[str]


class EndpointView(EndpointIn):
    """A stored endpoint with its version and timestamps."""

    version: int
    created_at: datetime
    updated_at: datetime


class LinkIn(BaseModel):
    """A served FHIR endpoint's discovery link to a bundle and its primary brand."""

    model_config = _BRAND_IN

    fhir_base_url: str
    bundle_id: str
    identifier: _IdentifierIn | None = None


class LinkView(LinkIn):
    """A stored discovery link with its version."""

    version: int
    updated_at: datetime


class BrandPreview(BaseModel):
    """The FHIR Bundle as published from the stored data, with the rule warnings."""

    bundle: dict[str, JsonValue]
    warnings: list[dict[str, str]]
