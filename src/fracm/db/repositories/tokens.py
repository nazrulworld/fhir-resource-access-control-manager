"""PostgreSQL repositories for access-token records, refresh tokens and assertion ``jti``s."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from sqlalchemy import delete, insert, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from fracm.db.tables import access_token as at_t
from fracm.db.tables import client as client_t
from fracm.db.tables import client_assertion_jti as jti_t
from fracm.db.tables import refresh_family as family_t
from fracm.db.tables import refresh_token as rt_t
from fracm.storage.records import (
    AccessTokenRecord,
    AtomicResult,
    RefreshFamily,
    RefreshKind,
    RefreshTokenRecord,
)

if TYPE_CHECKING:
    from datetime import datetime
    from uuid import UUID

    from pydantic import JsonValue
    from sqlalchemy import ColumnElement, RowMapping
    from sqlalchemy.ext.asyncio import AsyncConnection

__all__ = [
    "SqlAccessTokenRepository",
    "SqlAssertionJtiRepository",
    "SqlRefreshTokenRepository",
]


def _json(value: object) -> dict[str, JsonValue]:
    return cast("dict[str, JsonValue]", value)


def _require_filter(user_id: str | None, client_id: str | None) -> None:
    if user_id is None and client_id is None:
        msg = "a user_id or client_id filter is required"
        raise ValueError(msg)


_CLIENT_ACTIVE = (client_t.c.status == "active").label("client_active")
"""``LEFT JOIN`` the client: a deleted client gives NULL, which is not active."""


def _access(m: RowMapping) -> AccessTokenRecord:
    return AccessTokenRecord(
        jti=m["jti"],
        client_id=m["client_id"],
        aud=m["aud"],
        scopes=m["scopes"],
        issued_at=m["issued_at"],
        expires_at=m["expires_at"],
        user_id=m["user_id"],
        context=_json(m["context"]),
        revoked_at=m["revoked_at"],
        code_id=m["code_id"],
        refresh_family_id=m["refresh_family_id"],
    )


class SqlAccessTokenRepository:
    """Access-token metadata in ``fracm_access_token``."""

    def __init__(self, connection: AsyncConnection) -> None:
        self._c = connection

    async def add(self, token: AccessTokenRecord) -> None:
        """Insert a record."""
        await self._c.execute(
            insert(at_t).values(
                jti=token.jti,
                client_id=token.client_id,
                user_id=token.user_id,
                aud=token.aud,
                scopes=token.scopes,
                context=token.context,
                issued_at=token.issued_at,
                expires_at=token.expires_at,
                revoked_at=token.revoked_at,
                code_id=token.code_id,
                refresh_family_id=token.refresh_family_id,
            )
        )

    async def get(self, jti: str) -> AccessTokenRecord | None:
        """Return the record, or None."""
        result = await self._c.execute(select(at_t).where(at_t.c.jti == jti))
        m = result.mappings().first()
        return None if m is None else _access(m)

    async def _revoke(self, condition: ColumnElement[bool], now: datetime) -> int:
        result = await self._c.execute(
            update(at_t).where(condition, at_t.c.revoked_at.is_(None)).values(revoked_at=now)
        )
        return result.rowcount

    async def revoke_by_code(self, code_id: UUID, now: datetime) -> int:
        """Revoke the tokens issued from a code."""
        return await self._revoke(at_t.c.code_id == code_id, now)

    async def revoke_by_family(self, family_id: UUID, now: datetime) -> int:
        """Revoke the tokens issued from a refresh family."""
        return await self._revoke(at_t.c.refresh_family_id == family_id, now)

    async def inspect(self, jti: str) -> tuple[AccessTokenRecord, bool] | None:
        """Return the record and the client's activity in one ``SELECT … LEFT JOIN``."""
        result = await self._c.execute(
            select(at_t, _CLIENT_ACTIVE)
            .select_from(at_t.outerjoin(client_t, client_t.c.client_id == at_t.c.client_id))
            .where(at_t.c.jti == jti)
        )
        m = result.mappings().first()
        return None if m is None else (_access(m), bool(m["client_active"]))

    async def revoke(self, jti: str, now: datetime) -> bool:
        """Revoke one token."""
        return bool(await self._revoke(at_t.c.jti == jti, now))

    @staticmethod
    def _standalone(
        user_id: str | None, client_id: str | None, now: datetime
    ) -> ColumnElement[bool]:
        condition = (
            at_t.c.refresh_family_id.is_(None)
            & at_t.c.revoked_at.is_(None)
            & (at_t.c.expires_at > now)
        )
        if user_id is not None:
            condition &= at_t.c.user_id == user_id
        if client_id is not None:
            condition &= at_t.c.client_id == client_id
        return condition

    async def revoke_standalone(
        self, *, user_id: str | None, client_id: str | None, now: datetime
    ) -> int:
        """Revoke the live tokens without a family that match the filter."""
        _require_filter(user_id, client_id)
        return await self._revoke(self._standalone(user_id, client_id, now), now)

    async def list_standalone_active(
        self, *, user_id: str | None, client_id: str | None, now: datetime
    ) -> list[AccessTokenRecord]:
        """Return the live tokens without a family that match the filter."""
        result = await self._c.execute(
            select(at_t)
            .where(self._standalone(user_id, client_id, now))
            .order_by(at_t.c.issued_at, at_t.c.jti)
        )
        return [_access(m) for m in result.mappings()]


def _family(m: RowMapping) -> RefreshFamily:
    return RefreshFamily(
        id=m["id"],
        client_id=m["client_id"],
        user_id=m["user_id"],
        aud=m["aud"],
        scopes=m["scopes"],
        kind=cast("RefreshKind", m["kind"]),
        code_id=m["code_id"],
        auth_time=m["auth_time"],
        created_at=m["created_at"],
        absolute_expires_at=m["absolute_expires_at"],
        context=_json(m["context"]),
        requested_syntax=m["requested_syntax"],
        session_id=m["session_id"],
        nonce=m["nonce"],
        revoked_at=m["revoked_at"],
    )


def _token(m: RowMapping) -> RefreshTokenRecord:
    return RefreshTokenRecord(
        token_digest=m["token_digest"],
        family_id=m["family_id"],
        issued_at=m["issued_at"],
        idle_expires_at=m["idle_expires_at"],
        rotated_at=m["rotated_at"],
    )


class SqlRefreshTokenRepository:
    """Refresh families and tokens in ``fracm_refresh_family`` and ``fracm_refresh_token``."""

    def __init__(self, connection: AsyncConnection) -> None:
        self._c = connection

    async def create_family(self, family: RefreshFamily) -> None:
        """Insert a family."""
        await self._c.execute(
            insert(family_t).values(
                id=family.id,
                client_id=family.client_id,
                user_id=family.user_id,
                aud=family.aud,
                scopes=family.scopes,
                requested_syntax=family.requested_syntax,
                context=family.context,
                kind=family.kind,
                session_id=family.session_id,
                code_id=family.code_id,
                auth_time=family.auth_time,
                nonce=family.nonce,
                created_at=family.created_at,
                absolute_expires_at=family.absolute_expires_at,
                revoked_at=family.revoked_at,
            )
        )

    async def get_family(self, family_id: UUID) -> RefreshFamily | None:
        """Return the family, or None."""
        result = await self._c.execute(select(family_t).where(family_t.c.id == family_id))
        row = result.mappings().first()
        return None if row is None else _family(row)

    async def add_token(self, token: RefreshTokenRecord) -> None:
        """Insert a token."""
        await self._c.execute(
            insert(rt_t).values(
                token_digest=token.token_digest,
                family_id=token.family_id,
                issued_at=token.issued_at,
                idle_expires_at=token.idle_expires_at,
                rotated_at=token.rotated_at,
            )
        )

    async def rotate_atomic(self, digest: bytes, now: datetime) -> AtomicResult[RefreshTokenRecord]:
        """Rotate once; presenting a rotated token again is a replay (data-model §5)."""
        result = await self._c.execute(
            update(rt_t)
            .where(
                rt_t.c.token_digest == digest,
                rt_t.c.rotated_at.is_(None),
                rt_t.c.idle_expires_at > now,
            )
            .values(rotated_at=now)
            .returning(*rt_t.c)
        )
        row = result.mappings().first()
        if row is not None:
            return AtomicResult("ok", _token(row))
        existing = await self._c.execute(
            select(rt_t).where(rt_t.c.token_digest == digest, rt_t.c.rotated_at.is_not(None))
        )
        used = existing.mappings().first()
        return AtomicResult("not-found") if used is None else AtomicResult("replay", _token(used))

    async def _revoke(self, condition: ColumnElement[bool], now: datetime) -> list[UUID]:
        result = await self._c.execute(
            update(family_t)
            .where(condition, family_t.c.revoked_at.is_(None))
            .values(revoked_at=now)
            .returning(family_t.c.id)
        )
        return list(result.scalars())

    async def revoke_family(self, family_id: UUID, now: datetime) -> bool:
        """Revoke one family."""
        return bool(await self._revoke(family_t.c.id == family_id, now))

    async def revoke_by_code(self, code_id: UUID, now: datetime) -> list[UUID]:
        """Revoke the families created from a code."""
        return await self._revoke(family_t.c.code_id == code_id, now)

    async def revoke_by_session(self, session_id: UUID, now: datetime) -> list[UUID]:
        """Revoke the online families of a session."""
        return await self._revoke(
            (family_t.c.session_id == session_id) & (family_t.c.kind == "online"), now
        )

    async def inspect(self, digest: bytes) -> tuple[RefreshTokenRecord, RefreshFamily, bool] | None:
        """Return the token, its family and the client's activity in one query."""
        token_cols = [c.label(f"t_{c.name}") for c in rt_t.c]
        result = await self._c.execute(
            select(*token_cols, family_t, _CLIENT_ACTIVE)
            .select_from(
                rt_t.join(family_t, family_t.c.id == rt_t.c.family_id).outerjoin(
                    client_t, client_t.c.client_id == family_t.c.client_id
                )
            )
            .where(rt_t.c.token_digest == digest)
        )
        m = result.mappings().first()
        if m is None:
            return None
        token = RefreshTokenRecord(
            token_digest=m["t_token_digest"],
            family_id=m["t_family_id"],
            issued_at=m["t_issued_at"],
            idle_expires_at=m["t_idle_expires_at"],
            rotated_at=m["t_rotated_at"],
        )
        return token, _family(m), bool(m["client_active"])

    @staticmethod
    def _live(user_id: str | None, client_id: str | None, now: datetime) -> ColumnElement[bool]:
        condition = family_t.c.revoked_at.is_(None) & (family_t.c.absolute_expires_at > now)
        if user_id is not None:
            condition &= family_t.c.user_id == user_id
        if client_id is not None:
            condition &= family_t.c.client_id == client_id
        return condition

    async def revoke_families(
        self, *, user_id: str | None, client_id: str | None, now: datetime
    ) -> list[UUID]:
        """Revoke the live families that match the filter."""
        _require_filter(user_id, client_id)
        return await self._revoke(self._live(user_id, client_id, now), now)

    async def list_active_families(
        self, *, user_id: str | None, client_id: str | None, now: datetime
    ) -> list[RefreshFamily]:
        """Return the live families that match the filter, oldest first."""
        result = await self._c.execute(
            select(family_t)
            .where(self._live(user_id, client_id, now))
            .order_by(family_t.c.created_at, family_t.c.id)
        )
        return [_family(m) for m in result.mappings()]


class SqlAssertionJtiRepository:
    """Client assertion ``jti`` replay protection in ``fracm_client_assertion_jti``."""

    def __init__(self, connection: AsyncConnection) -> None:
        self._c = connection

    async def record(self, client_id: str, jti: str, expires_at: datetime, now: datetime) -> bool:
        """``INSERT … ON CONFLICT DO UPDATE … WHERE expired RETURNING 1``: no row is a replay."""
        stmt = pg_insert(jti_t).values(client_id=client_id, jti=jti, expires_at=expires_at)
        result = await self._c.execute(
            stmt.on_conflict_do_update(
                index_elements=[jti_t.c.client_id, jti_t.c.jti],
                set_={"expires_at": stmt.excluded.expires_at},
                where=jti_t.c.expires_at <= now,
            ).returning(jti_t.c.jti)
        )
        return result.first() is not None

    async def purge_expired(self, now: datetime) -> int:
        """Delete expired entries."""
        result = await self._c.execute(delete(jti_t).where(jti_t.c.expires_at <= now))
        return result.rowcount
