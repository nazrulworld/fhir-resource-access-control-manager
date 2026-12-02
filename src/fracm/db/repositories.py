"""PostgreSQL repositories using SQLAlchemy Core on an ``AsyncConnection``.

Optimistic concurrency uses an explicit ``WHERE version = :expected`` with a row-count check
(FR-017). Initial access tokens are consumed with a single conditional ``UPDATE``, which is
atomic under concurrency.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from sqlalchemy import delete, insert, select, tuple_, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError

from fracm.clients.errors import ClientConflictError, DuplicateClientError
from fracm.clients.model import (
    Client,
    ClientStatus,
    ClientType,
    GrantType,
    RegistrationOrigin,
    SecretState,
    TokenEndpointAuthMethod,
)
from fracm.clients.ports import InitialAccessToken
from fracm.db.tables import client as client_t
from fracm.db.tables import initial_access_token as iat_t
from fracm.db.tables import registration_access_token as rat_t
from fracm.scopes import ParseOptions, parse_scopes, render_scopes

if TYPE_CHECKING:
    from collections.abc import Mapping
    from datetime import datetime
    from uuid import UUID

    from pydantic import JsonValue
    from sqlalchemy import RowMapping
    from sqlalchemy.ext.asyncio import AsyncConnection

__all__ = [
    "SqlClientRepository",
    "SqlInitialAccessTokenRepository",
    "SqlRegistrationTokenRepository",
    "SqlUnitOfWork",
]

_STORED_SCOPES = ParseOptions(validate_resource_types=False)


def _client_values(client: Client) -> dict[str, object]:
    return {
        "client_id": client.client_id,
        "client_type": str(client.client_type),
        "token_endpoint_auth_method": str(client.token_endpoint_auth_method),
        "grant_types": sorted(str(g) for g in client.grant_types),
        "redirect_uris": list(client.redirect_uris),
        "launch_uri": client.launch_uri,
        "allowed_scopes": render_scopes(client.allowed_scopes),
        "allowed_audiences": sorted(client.allowed_audiences),
        "jwks_uri": client.jwks_uri,
        "jwks": dict(client.jwks) if client.jwks is not None else None,
        "token_endpoint_auth_signing_alg": client.token_endpoint_auth_signing_alg,
        "secret_expires_at": client.secret_expires_at,
        "client_name": client.client_name,
        "metadata": dict(client.metadata),
        "status": str(client.status),
        "origin": str(client.origin),
        "created_at": client.created_at,
        "updated_at": client.updated_at,
        "version": client.version,
    }


def _row_to_client(m: RowMapping) -> Client:
    return Client(
        client_id=cast("str", m["client_id"]),
        client_type=ClientType(cast("str", m["client_type"])),
        token_endpoint_auth_method=TokenEndpointAuthMethod(
            cast("str", m["token_endpoint_auth_method"])
        ),
        grant_types=frozenset(GrantType(g) for g in cast("list[str]", m["grant_types"])),
        redirect_uris=tuple(cast("list[str]", m["redirect_uris"])),
        launch_uri=cast("str | None", m["launch_uri"]),
        allowed_scopes=parse_scopes(cast("str", m["allowed_scopes"]), options=_STORED_SCOPES),
        allowed_audiences=frozenset(cast("list[str]", m["allowed_audiences"])),
        jwks_uri=cast("str | None", m["jwks_uri"]),
        jwks=cast("Mapping[str, JsonValue] | None", m["jwks"]),
        token_endpoint_auth_signing_alg=cast("str | None", m["token_endpoint_auth_signing_alg"]),
        client_name=cast("str | None", m["client_name"]),
        metadata=cast("Mapping[str, JsonValue]", m["metadata"]),
        status=ClientStatus(cast("str", m["status"])),
        origin=RegistrationOrigin(cast("str", m["origin"])),
        created_at=cast("datetime", m["created_at"]),
        updated_at=cast("datetime", m["updated_at"]),
        version=cast("int", m["version"]),
        secret_expires_at=cast("datetime | None", m["secret_expires_at"]),
    )


class SqlClientRepository:
    """:class:`~fracm.clients.ports.ClientRepository` on PostgreSQL."""

    def __init__(self, connection: AsyncConnection) -> None:
        self._c = connection

    async def add(self, client: Client, secret: SecretState | None) -> None:
        """Insert a client and, for symmetric clients, its secret verifiers."""
        values = _client_values(client)
        if secret is not None:
            values.update(_secret_values(secret))
        try:
            async with self._c.begin_nested():
                await self._c.execute(insert(client_t).values(**values))
        except IntegrityError as exc:
            raise DuplicateClientError(client.client_id) from exc

    async def get(self, client_id: str) -> Client | None:
        """Return the client, or None."""
        result = await self._c.execute(select(client_t).where(client_t.c.client_id == client_id))
        row = result.mappings().first()
        return _row_to_client(row) if row is not None else None

    async def list_page(
        self,
        *,
        status: ClientStatus | None,
        client_type: ClientType | None,
        limit: int,
        after: tuple[datetime, str] | None,
    ) -> list[Client]:
        """Return a keyset page ordered by ``(created_at, client_id)``."""
        query = select(client_t).order_by(client_t.c.created_at, client_t.c.client_id).limit(limit)
        if status is not None:
            query = query.where(client_t.c.status == str(status))
        if client_type is not None:
            query = query.where(client_t.c.client_type == str(client_type))
        if after is not None:
            query = query.where(tuple_(client_t.c.created_at, client_t.c.client_id) > after)
        return [_row_to_client(r) for r in (await self._c.execute(query)).mappings().all()]

    async def update(self, client: Client, *, expected_version: int) -> None:
        """Replace the client if it is still at ``expected_version``."""
        values = _client_values(client)
        del values["client_id"]
        result = await self._c.execute(
            update(client_t)
            .where(client_t.c.client_id == client.client_id)
            .where(client_t.c.version == expected_version)
            .values(**values)
        )
        if result.rowcount != 1:
            raise ClientConflictError(client.client_id, expected_version)

    async def delete(self, client_id: str) -> bool:
        """Delete the client. Its registration token is removed by ``ON DELETE CASCADE``."""
        result = await self._c.execute(delete(client_t).where(client_t.c.client_id == client_id))
        return result.rowcount == 1

    async def get_secret_state(self, client_id: str) -> SecretState | None:
        """Return the secret verifiers, or None for clients without a secret."""
        row = (
            await self._c.execute(
                select(
                    client_t.c.secret_verifier,
                    client_t.c.secret_expires_at,
                    client_t.c.previous_secret_verifier,
                    client_t.c.previous_secret_valid_until,
                ).where(client_t.c.client_id == client_id)
            )
        ).first()
        if row is None or row.secret_verifier is None:
            return None
        return SecretState(
            verifier=row.secret_verifier,
            expires_at=row.secret_expires_at,
            previous_verifier=row.previous_secret_verifier,
            previous_valid_until=row.previous_secret_valid_until,
        )

    async def set_secret_state(self, client_id: str, state: SecretState | None) -> None:
        """Store (or clear, with None) the secret verifiers."""
        values = (
            _secret_values(state)
            if state is not None
            else {
                "secret_verifier": None,
                "secret_expires_at": None,
                "previous_secret_verifier": None,
                "previous_secret_valid_until": None,
            }
        )
        await self._c.execute(
            update(client_t).where(client_t.c.client_id == client_id).values(**values)
        )


def _secret_values(state: SecretState) -> dict[str, object]:
    return {
        "secret_verifier": state.verifier,
        "secret_expires_at": state.expires_at,
        "previous_secret_verifier": state.previous_verifier,
        "previous_secret_valid_until": state.previous_valid_until,
    }


def _row_to_iat(m: RowMapping) -> InitialAccessToken:
    return InitialAccessToken(
        id=cast("UUID", m["id"]),
        token_digest=cast("bytes", m["token_digest"]),
        profile=cast("str", m["profile"]),
        max_uses=cast("int", m["max_uses"]),
        uses=cast("int", m["uses"]),
        expires_at=cast("datetime", m["expires_at"]),
        created_at=cast("datetime", m["created_at"]),
        description=cast("str | None", m["description"]),
        revoked_at=cast("datetime | None", m["revoked_at"]),
        created_by=cast("str | None", m["created_by"]),
    )


class SqlInitialAccessTokenRepository:
    """:class:`~fracm.clients.ports.InitialAccessTokenRepository` on PostgreSQL."""

    def __init__(self, connection: AsyncConnection) -> None:
        self._c = connection

    async def add(self, token: InitialAccessToken) -> None:
        """Insert a token."""
        await self._c.execute(
            insert(iat_t).values(
                id=token.id,
                token_digest=token.token_digest,
                description=token.description,
                profile=token.profile,
                max_uses=token.max_uses,
                uses=token.uses,
                expires_at=token.expires_at,
                revoked_at=token.revoked_at,
                created_at=token.created_at,
                created_by=token.created_by,
            )
        )

    async def find_active(self, digest: bytes, now: datetime) -> InitialAccessToken | None:
        """Return the usable token with this digest, or None."""
        row = (
            (
                await self._c.execute(
                    select(iat_t)
                    .where(iat_t.c.token_digest == digest)
                    .where(iat_t.c.revoked_at.is_(None))
                    .where(iat_t.c.expires_at > now)
                    .where(iat_t.c.uses < iat_t.c.max_uses)
                )
            )
            .mappings()
            .first()
        )
        return _row_to_iat(row) if row is not None else None

    async def consume(self, token_id: UUID, now: datetime) -> bool:
        """Use one use of the token with one conditional ``UPDATE`` (atomic)."""
        result = await self._c.execute(
            update(iat_t)
            .where(iat_t.c.id == token_id)
            .where(iat_t.c.uses < iat_t.c.max_uses)
            .where(iat_t.c.revoked_at.is_(None))
            .where(iat_t.c.expires_at > now)
            .values(uses=iat_t.c.uses + 1)
        )
        return result.rowcount == 1

    async def list(self) -> list[InitialAccessToken]:
        """Return all tokens, newest first."""
        rows = await self._c.execute(select(iat_t).order_by(iat_t.c.created_at.desc()))
        return [_row_to_iat(r) for r in rows.mappings().all()]

    async def revoke(self, token_id: UUID, now: datetime) -> bool:
        """Revoke a token."""
        result = await self._c.execute(
            update(iat_t).where(iat_t.c.id == token_id).values(revoked_at=now)
        )
        return result.rowcount == 1


class SqlRegistrationTokenRepository:
    """:class:`~fracm.clients.ports.RegistrationTokenRepository` on PostgreSQL."""

    def __init__(self, connection: AsyncConnection) -> None:
        self._c = connection

    async def set(self, client_id: str, digest: bytes, issued_at: datetime) -> None:
        """Store or replace a client's registration access token digest."""
        statement = pg_insert(rat_t).values(
            client_id=client_id, token_digest=digest, issued_at=issued_at
        )
        await self._c.execute(
            statement.on_conflict_do_update(
                index_elements=[rat_t.c.client_id],
                set_={"token_digest": digest, "issued_at": issued_at},
            )
        )

    async def find_client(self, digest: bytes) -> str | None:
        """Return the client id owning ``digest``, or None."""
        row = (
            await self._c.execute(select(rat_t.c.client_id).where(rat_t.c.token_digest == digest))
        ).first()
        return cast("str", row.client_id) if row is not None else None

    async def delete(self, client_id: str) -> None:
        """Remove a client's token."""
        await self._c.execute(delete(rat_t).where(rat_t.c.client_id == client_id))


class SqlUnitOfWork:
    """The repositories bound to one connection and transaction."""

    def __init__(self, connection: AsyncConnection) -> None:
        self.clients = SqlClientRepository(connection)
        self.initial_access_tokens = SqlInitialAccessTokenRepository(connection)
        self.registration_tokens = SqlRegistrationTokenRepository(connection)
