"""Domain model of the client registry (data-model.md §2)."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING, Generic, TypeVar

from fracm.oauth import ClientType, GrantType, TokenEndpointAuthMethod

if TYPE_CHECKING:
    from collections.abc import Mapping
    from datetime import datetime

    from pydantic import JsonValue

    from fracm.appstate.model import StateCodeTrust
    from fracm.scopes import ScopeSet

__all__ = [
    "Client",
    "ClientDraft",
    "ClientEvent",
    "ClientEventType",
    "ClientStatus",
    "ClientType",
    "GrantType",
    "IssuedSecret",
    "Page",
    "RegistrationOrigin",
    "Secret",
    "SecretState",
    "TokenEndpointAuthMethod",
]

T = TypeVar("T")


class ClientStatus(StrEnum):
    """Lifecycle state of a client. Deletion is terminal and has no state."""

    ACTIVE = "active"
    DISABLED = "disabled"


class RegistrationOrigin(StrEnum):
    """How a client was registered."""

    ADMINISTRATIVE = "administrative"
    DYNAMIC = "dynamic"


class ClientEventType(StrEnum):
    """Kinds of client lifecycle events (FR-020)."""

    CREATED = "created"
    UPDATED = "updated"
    DISABLED = "disabled"
    ENABLED = "enabled"
    SECRET_ROTATED = "secret-rotated"
    DELETED = "deleted"


class Secret(str):
    """A credential value whose ``str`` and ``repr`` are masked (SC-008).

    Use :meth:`reveal` to read the actual value, for example to put it in the single response
    that hands it to the client.
    """

    __slots__ = ()

    def reveal(self) -> str:
        """Return the real value."""
        return str.__str__(self)

    def __str__(self) -> str:
        return "**********"

    def __repr__(self) -> str:
        return "Secret('**********')"

    def __format__(self, format_spec: str) -> str:
        return format("**********", format_spec)


@dataclass(frozen=True, slots=True)
class IssuedSecret:
    """A newly issued client secret. It is returned once and never stored in clear."""

    value: Secret
    expires_at: datetime | None


@dataclass(frozen=True, slots=True)
class SecretState:
    """The stored verifiers of a symmetric client's secret (FR-014)."""

    verifier: str
    expires_at: datetime | None = None
    previous_verifier: str | None = None
    previous_valid_until: datetime | None = None


def _empty_metadata() -> Mapping[str, JsonValue]:
    return {}


@dataclass(frozen=True, slots=True)
class ClientDraft:
    """Input for creating or replacing a client, before validation.

    Field names follow RFC 7591 where one exists (contracts/client-metadata.md).
    """

    client_type: ClientType
    token_endpoint_auth_method: TokenEndpointAuthMethod | None = None
    grant_types: tuple[str, ...] = (GrantType.AUTHORIZATION_CODE,)
    redirect_uris: tuple[str, ...] = ()
    launch_uri: str | None = None
    scope: str = ""
    allowed_audiences: tuple[str, ...] = ()
    jwks_uri: str | None = None
    jwks: Mapping[str, JsonValue] | None = None
    token_endpoint_auth_signing_alg: str | None = None
    client_name: str | None = None
    metadata: Mapping[str, JsonValue] = field(default_factory=_empty_metadata)
    client_id: str | None = None
    status: ClientStatus = ClientStatus.ACTIVE
    pre_authorized: bool = False
    app_state_trust: tuple[StateCodeTrust, ...] = ()


@dataclass(frozen=True, slots=True)
class Client:
    """A registered client (FR-011). It never contains secret values or private keys.

    Attributes:
        client_id: The unique identifier.
        client_type: Public, confidential-symmetric or confidential-asymmetric.
        token_endpoint_auth_method: How the client authenticates at the token endpoint.
        grant_types: The grant types the client may use.
        redirect_uris: The registered redirect URIs, in order. Compared by exact match.
        launch_uri: The app's EHR launch URL, if any.
        allowed_scopes: The scopes the client may be granted, in canonical form. Use this as
            the ``allowed`` argument of :func:`fracm.scopes.negotiate` (FR-019).
        allowed_audiences: The FHIR base URLs the client may obtain access for. Empty means
            every configured endpoint (FR-034).
        jwks_uri: The JWK Set URL (asymmetric clients).
        jwks: The inline public JWK Set (asymmetric clients).
        token_endpoint_auth_signing_alg: An optional restriction on the signing algorithm.
        client_name: The display name.
        metadata: Other RFC 7591 metadata: localised names, URIs, contacts, software id and
            version, and unknown fields that are echoed back.
        status: Active or disabled.
        origin: Administrative or dynamic registration.
        created_at: Creation time (UTC).
        updated_at: Time of the last change (UTC).
        version: The optimistic-concurrency version, incremented on every change.
        secret_expires_at: When the current secret expires, for symmetric clients.
    """

    client_id: str
    client_type: ClientType
    token_endpoint_auth_method: TokenEndpointAuthMethod
    grant_types: frozenset[GrantType]
    redirect_uris: tuple[str, ...]
    launch_uri: str | None
    allowed_scopes: ScopeSet
    allowed_audiences: frozenset[str]
    jwks_uri: str | None
    jwks: Mapping[str, JsonValue] | None
    token_endpoint_auth_signing_alg: str | None
    client_name: str | None
    metadata: Mapping[str, JsonValue]
    status: ClientStatus
    origin: RegistrationOrigin
    created_at: datetime
    updated_at: datetime
    version: int
    secret_expires_at: datetime | None = None
    pre_authorized: bool = False
    """Approve this client's requests without asking for consent (set by an administrator)."""
    app_state_trust: tuple[StateCodeTrust, ...] = ()
    """The App State codes this client may reach, set by an administrator (experimental,
    feature 006 FR-012). Empty means the origin default of
    :func:`fracm.appstate.effective_trust`."""

    @property
    def is_backend_service(self) -> bool:
        """Return True if the client may use the ``client_credentials`` grant."""
        return GrantType.CLIENT_CREDENTIALS in self.grant_types


@dataclass(frozen=True, slots=True)
class ClientEvent:
    """A client lifecycle notification (FR-020). It never carries secrets."""

    type: ClientEventType
    client_id: str
    actor: str | None
    changed_fields: frozenset[str]
    occurred_at: datetime
    origin: RegistrationOrigin = RegistrationOrigin.ADMINISTRATIVE


@dataclass(frozen=True, slots=True)
class Page(Generic[T]):
    """One page of a keyset-paginated listing."""

    items: tuple[T, ...]
    next_cursor: str | None
