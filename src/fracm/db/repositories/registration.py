"""PostgreSQL repositories for initial access tokens and registration access tokens."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from sqlalchemy import delete, insert, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from fracm.clients.ports import InitialAccessToken
from fracm.db.tables import initial_access_token as iat_t
from fracm.db.tables import registration_access_token as rat_t

if TYPE_CHECKING:
    from datetime import datetime
    from uuid import UUID

    from sqlalchemy import RowMapping
    from sqlalchemy.ext.asyncio import AsyncConnection

__all__ = ["SqlInitialAccessTokenRepository", "SqlRegistrationTokenRepository"]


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
