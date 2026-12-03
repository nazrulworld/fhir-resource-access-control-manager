"""Token value objects shared by the authorization flow and the token endpoint."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Final

from fracm.context import LaunchContext
from fracm.scopes import ParseOptions, ScopeSet, ScopeSyntax, parse_scopes

if TYPE_CHECKING:
    from datetime import datetime
    from uuid import UUID

    from pydantic import JsonValue

    from fracm.storage.records import AuthorizationCodeRecord

__all__ = ["STORED_SCOPES", "GrantContext", "IssuedTokens", "MintedToken", "RedeemedCode"]

STORED_SCOPES: Final = ParseOptions(validate_resource_types=False)
"""Re-parsing stored, already-validated canonical scopes (any FHIR version)."""

_LAUNCH: Final = "launch"
_FHIR_USER: Final = "fhirUser"


@dataclass(frozen=True, slots=True)
class GrantContext:
    """What a grant carries besides scopes: the launch context and the ``fhirUser`` reference.

    It is stored in the ``context`` column of codes, refresh families and token records.
    """

    launch: LaunchContext = field(default_factory=LaunchContext)
    fhir_user: str | None = None

    def to_json(self) -> dict[str, JsonValue]:
        """Return the stored form."""
        return {_LAUNCH: self.launch.to_json(), _FHIR_USER: self.fhir_user}

    @classmethod
    def from_json(cls, data: dict[str, JsonValue]) -> GrantContext:
        """Read the stored form."""
        fhir_user = data.get(_FHIR_USER)
        return cls(
            launch=LaunchContext.model_validate(data.get(_LAUNCH) or {}),
            fhir_user=fhir_user if isinstance(fhir_user, str) else None,
        )


@dataclass(frozen=True, slots=True)
class RedeemedCode:
    """A successfully redeemed authorization code: everything needed to issue tokens."""

    code_id: UUID
    client_id: str
    user_id: str
    session_id: UUID
    aud: str
    scopes: ScopeSet
    context: GrantContext
    auth_time: datetime
    requested_syntax: ScopeSyntax | None = None
    nonce: str | None = None

    @classmethod
    def from_record(cls, record: AuthorizationCodeRecord) -> RedeemedCode:
        """Build from the stored code."""
        return cls(
            code_id=record.id,
            client_id=record.client_id,
            user_id=record.user_id,
            session_id=record.session_id,
            aud=record.aud,
            scopes=parse_scopes(record.scopes, options=STORED_SCOPES),
            context=GrantContext.from_json(record.context),
            auth_time=record.auth_time,
            requested_syntax=(
                None if record.requested_syntax is None else ScopeSyntax(record.requested_syntax)
            ),
            nonce=record.nonce,
        )


@dataclass(frozen=True, slots=True)
class MintedToken:
    """A signed JWT and its identifiers."""

    token: str = field(repr=False)
    jti: str
    issued_at: datetime
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class IssuedTokens:
    """The result of a token request (app-launch.html#response-5)."""

    access_token: str = field(repr=False)
    expires_in: int
    scope: str
    context: LaunchContext
    refresh_token: str | None = field(default=None, repr=False)
    id_token: str | None = field(default=None, repr=False)
    token_type: str = "Bearer"

    def to_response(self) -> dict[str, JsonValue]:
        """Return the JSON token response body, including the launch context parameters."""
        body: dict[str, JsonValue] = {
            "access_token": self.access_token,
            "token_type": self.token_type,
            "expires_in": self.expires_in,
            "scope": self.scope,
        }
        if self.refresh_token is not None:
            body["refresh_token"] = self.refresh_token
        if self.id_token is not None:
            body["id_token"] = self.id_token
        context = self.context.to_token_response()
        return {**context, **body}
