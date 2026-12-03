"""Issuing, refreshing and revoking tokens (framework-free)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING
from uuid import uuid4

from fracm.clients.secrets import token_digest
from fracm.config import ConfigurationError
from fracm.context import LaunchContext
from fracm.scopes import (
    IdentityScopeName,
    InvalidScopeError,
    RefreshScope,
    ScopeNotSubsetError,
    ScopeSet,
    ScopeSyntax,
    check_refresh_scope,
    parse_scopes,
    render_scopes,
)
from fracm.storage.ports import SystemClock
from fracm.storage.records import AccessTokenRecord, RefreshFamily
from fracm.tokens.access import mint_access_token
from fracm.tokens.id_token import mint_id_token
from fracm.tokens.model import STORED_SCOPES, GrantContext, IssuedTokens
from fracm.tokens.refresh import (
    RefreshError,
    new_refresh_token,
    refresh_kind,
    refresh_lifetimes,
)

if TYPE_CHECKING:
    from datetime import datetime
    from uuid import UUID

    from fracm.clients.model import Client
    from fracm.config import AuthorizationServerSettings
    from fracm.keys import KeyProvider
    from fracm.storage.ports import Clock, SessionProvider, UnitOfWork
    from fracm.tokens.model import RedeemedCode

__all__ = ["TokenService"]


@dataclass(frozen=True, slots=True)
class _Grant:
    """What every issuance needs, whether from a code or a refresh token."""

    client_id: str
    user_id: str
    aud: str
    scopes: ScopeSet
    context: GrantContext
    auth_time: datetime
    syntax: ScopeSyntax | None
    nonce: str | None
    code_id: UUID | None = None
    family_id: UUID | None = None


class TokenService:
    """Mints access and ID tokens, manages refresh-token families, and keeps revocable records.

    Args:
        settings: The server settings (``issuer`` is required).
        keys: The signing key provider.
        sessions: The storage.
        clock: The time source.
    """

    def __init__(
        self,
        *,
        settings: AuthorizationServerSettings,
        keys: KeyProvider,
        sessions: SessionProvider,
        clock: Clock | None = None,
    ) -> None:
        if settings.issuer is None:
            msg = "TokenService requires AuthorizationServerSettings.issuer"
            raise ConfigurationError((msg,))
        self._settings = settings
        self._issuer = settings.issuer
        self._tokens = settings.tokens
        self._keys = keys
        self._sessions = sessions
        self._clock = clock or SystemClock()

    # --- authorization code ------------------------------------------------------------------

    async def issue_for_code(self, grant: RedeemedCode, *, client: Client) -> IssuedTokens:
        """Issue the tokens for a redeemed authorization code.

        Records are stored with the code id, so a replayed code can revoke them (FR-016). An
        ID token is added when ``openid`` was granted, and a refresh token when
        ``offline_access`` or ``online_access`` was granted and the endpoint allows it.
        """
        now = self._clock.now()
        scopes = grant.scopes
        kind = refresh_kind(scopes, settings=self._settings, aud=grant.aud)
        if kind is None:
            scopes = ScopeSet.of(*(s for s in scopes if not isinstance(s, RefreshScope)))
        refresh_token: str | None = None
        family_id: UUID | None = None
        if kind is not None:
            family_id = uuid4()
            async with self._sessions() as uow:
                session = await uow.auth_sessions.get(grant.session_id)
                absolute, idle = refresh_lifetimes(
                    kind, settings=self._settings, now=now, session=session
                )
                await uow.refresh_tokens.create_family(
                    RefreshFamily(
                        id=family_id,
                        client_id=client.client_id,
                        user_id=grant.user_id,
                        aud=grant.aud,
                        scopes=render_scopes(scopes),
                        kind=kind,
                        code_id=grant.code_id,
                        auth_time=grant.auth_time,
                        created_at=now,
                        absolute_expires_at=absolute,
                        context=grant.context.to_json(),
                        requested_syntax=None
                        if grant.requested_syntax is None
                        else grant.requested_syntax.value,
                        session_id=grant.session_id,
                        nonce=grant.nonce,
                    )
                )
                refresh_token, record = new_refresh_token(
                    family_id, now=now, idle=idle, absolute_expires_at=absolute
                )
                await uow.refresh_tokens.add_token(record)
        return await self._issue(
            _Grant(
                client_id=client.client_id,
                user_id=grant.user_id,
                aud=grant.aud,
                scopes=scopes,
                context=grant.context,
                auth_time=grant.auth_time,
                syntax=grant.requested_syntax,
                nonce=grant.nonce,
                code_id=grant.code_id,
                family_id=family_id,
            ),
            refresh_token=refresh_token,
        )

    # --- client credentials ------------------------------------------------------------------

    async def issue_for_client(
        self,
        client: Client,
        *,
        aud: str,
        scopes: ScopeSet,
        syntax: ScopeSyntax | None = None,
    ) -> IssuedTokens:
        """Issue a backend-service access token (backend-services.html#response).

        The client is the subject (RFC 9068 §2.2). The token carries no user, launch context
        or ``auth_time``, lives ``tokens.backend_access_token_lifetime`` seconds (at most 300),
        and comes without a refresh token or ID token. Its record is revocable and
        introspectable like any other access token (FR-006).
        """
        now = self._clock.now()
        scope = render_scopes(scopes, syntax=syntax)
        lifetime = self._tokens.backend_access_token_lifetime
        access = await mint_access_token(
            self._keys,
            issuer=self._issuer,
            subject=client.client_id,
            audience=aud,
            client_id=client.client_id,
            scope=scope,
            issued_at=now,
            lifetime=lifetime,
        )
        async with self._sessions() as uow:
            await uow.access_tokens.add(
                AccessTokenRecord(
                    jti=access.jti,
                    client_id=client.client_id,
                    aud=aud,
                    scopes=scope,
                    issued_at=now,
                    expires_at=access.expires_at,
                )
            )
        return IssuedTokens(
            access_token=access.token, expires_in=lifetime, scope=scope, context=LaunchContext()
        )

    # --- refresh -----------------------------------------------------------------------------

    async def refresh(
        self, refresh_token: str, *, client: Client, scope: str | None = None
    ) -> IssuedTokens:
        """Rotate a refresh token and issue new tokens (app-launch.html#refresh-access-token).

        Raises:
            RefreshError: ``invalid_grant`` for unknown, expired, revoked, replayed or
                another client's tokens (a replay or a foreign client revokes the family);
                ``invalid_scope`` when ``scope`` is not a subset of the original grant.
        """
        now = self._clock.now()
        async with self._sessions() as uow:
            outcome = await self._rotate(uow, refresh_token, client=client, scope=scope, now=now)
        # Raise only after the unit of work has committed, so that revocations persist.
        if isinstance(outcome, RefreshError):
            raise outcome
        family, scopes, new_token = outcome
        syntax = None if family.requested_syntax is None else ScopeSyntax(family.requested_syntax)
        return await self._issue(
            _Grant(
                client_id=client.client_id,
                user_id=family.user_id,
                aud=family.aud,
                scopes=scopes,
                context=GrantContext.from_json(family.context),
                auth_time=family.auth_time,
                syntax=syntax,
                nonce=None,
                family_id=family.id,
            ),
            refresh_token=new_token,
        )

    async def _rotate(
        self,
        uow: UnitOfWork,
        refresh_token: str,
        *,
        client: Client,
        scope: str | None,
        now: datetime,
    ) -> tuple[RefreshFamily, ScopeSet, str] | RefreshError:
        result = await uow.refresh_tokens.rotate_atomic(token_digest(refresh_token), now)
        record = result.record
        if result.status == "not-found" or record is None:
            return RefreshError("invalid_grant", "the refresh token is invalid or expired")
        if result.status == "replay":
            await self._revoke_family(uow, record.family_id, now)
            return RefreshError("invalid_grant", "the refresh token was already used")
        family = await uow.refresh_tokens.get_family(record.family_id)
        if family is None or family.revoked_at is not None or family.absolute_expires_at <= now:
            return RefreshError("invalid_grant", "the grant has ended")
        if family.client_id != client.client_id:
            await self._revoke_family(uow, family.id, now)
            return RefreshError("invalid_grant", "the refresh token belongs to another client")
        session = None
        if family.kind == "online":
            if family.session_id is not None:
                session = await uow.auth_sessions.get(family.session_id)
            if session is None or not session.is_active(now):
                await self._revoke_family(uow, family.id, now)
                return RefreshError("invalid_grant", "the session of this grant has ended")
        original = parse_scopes(family.scopes, options=STORED_SCOPES)
        try:
            scopes = check_refresh_scope(scope or None, original=original)
        except (ScopeNotSubsetError, InvalidScopeError):
            return RefreshError(
                "invalid_scope", "scope must be the same as or narrower than the grant"
            )
        _, idle = refresh_lifetimes(family.kind, settings=self._settings, now=now, session=session)
        new_token, new_record = new_refresh_token(
            family.id, now=now, idle=idle, absolute_expires_at=family.absolute_expires_at
        )
        await uow.refresh_tokens.add_token(new_record)
        return family, scopes, new_token

    # --- revocation --------------------------------------------------------------------------

    async def revoke_for_code(self, code_id: UUID) -> int:
        """Revoke every token derived from a code (replay, FR-016); return the access count."""
        now = self._clock.now()
        async with self._sessions() as uow:
            count = await uow.access_tokens.revoke_by_code(code_id, now)
            for family_id in await uow.refresh_tokens.revoke_by_code(code_id, now):
                count += await uow.access_tokens.revoke_by_family(family_id, now)
        return count

    async def end_session(self, session_id: UUID) -> int:
        """Revoke the ``online_access`` grants of an ended session; return the families revoked."""
        now = self._clock.now()
        async with self._sessions() as uow:
            families = await uow.refresh_tokens.revoke_by_session(session_id, now)
            for family_id in families:
                await uow.access_tokens.revoke_by_family(family_id, now)
        return len(families)

    async def revoke_access_token(self, jti: str) -> bool:
        """Revoke one access token (RFC 7009 §2.1); return False if unknown or already revoked."""
        async with self._sessions() as uow:
            return await uow.access_tokens.revoke(jti, self._clock.now())

    async def revoke_grant(self, family_id: UUID) -> bool:
        """Revoke a refresh family and every access token issued from it (RFC 7009 §2.1).

        Returns:
            False if the family is unknown or was already revoked.
        """
        now = self._clock.now()
        async with self._sessions() as uow:
            revoked = await uow.refresh_tokens.revoke_family(family_id, now)
            await uow.access_tokens.revoke_by_family(family_id, now)
        return revoked

    # --- helpers -----------------------------------------------------------------------------

    @staticmethod
    async def _revoke_family(uow: UnitOfWork, family_id: UUID, now: datetime) -> None:
        await uow.refresh_tokens.revoke_family(family_id, now)
        await uow.access_tokens.revoke_by_family(family_id, now)

    async def _issue(self, grant: _Grant, *, refresh_token: str | None) -> IssuedTokens:
        now = self._clock.now()
        scope = render_scopes(grant.scopes, syntax=grant.syntax)
        wants_fhir_user = grant.scopes.has_identity(IdentityScopeName.FHIR_USER)
        fhir_user = grant.context.fhir_user if wants_fhir_user else None
        launch = grant.context.launch
        access = await mint_access_token(
            self._keys,
            issuer=self._issuer,
            subject=grant.user_id,
            audience=grant.aud,
            client_id=grant.client_id,
            scope=scope,
            issued_at=now,
            lifetime=self._tokens.access_token_lifetime,
            auth_time=grant.auth_time,
            patient=launch.patient,
            encounter=launch.encounter,
            fhir_user=fhir_user,
        )
        id_token: str | None = None
        if grant.scopes.has_identity(IdentityScopeName.OPENID):
            minted = await mint_id_token(
                self._keys,
                issuer=self._issuer,
                subject=grant.user_id,
                client_id=grant.client_id,
                issued_at=now,
                lifetime=self._tokens.id_token_lifetime,
                auth_time=grant.auth_time,
                nonce=grant.nonce,
                fhir_user=fhir_user,
                access_token=access.token,
            )
            id_token = minted.token
        async with self._sessions() as uow:
            await uow.access_tokens.add(
                AccessTokenRecord(
                    jti=access.jti,
                    client_id=grant.client_id,
                    aud=grant.aud,
                    scopes=scope,
                    issued_at=now,
                    expires_at=access.expires_at,
                    user_id=grant.user_id,
                    context=grant.context.to_json(),
                    code_id=grant.code_id,
                    refresh_family_id=grant.family_id,
                )
            )
        return IssuedTokens(
            access_token=access.token,
            expires_in=self._tokens.access_token_lifetime,
            scope=scope,
            context=launch,
            refresh_token=refresh_token,
            id_token=id_token,
        )
