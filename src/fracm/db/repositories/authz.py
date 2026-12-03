"""PostgreSQL repositories for sessions, transactions, launches, codes and consent."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from sqlalchemy import delete, insert, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from fracm.db.tables import auth_session as session_t
from fracm.db.tables import authorization_code as code_t
from fracm.db.tables import authorization_transaction as tx_t
from fracm.db.tables import consent as consent_t
from fracm.db.tables import launch as launch_t
from fracm.storage.records import (
    AtomicResult,
    AuthorizationCodeRecord,
    AuthSession,
    ConsentRecord,
    LaunchRecord,
    TransactionRecord,
    TransactionStatus,
)

if TYPE_CHECKING:
    from datetime import datetime
    from uuid import UUID

    from pydantic import JsonValue
    from sqlalchemy import RowMapping
    from sqlalchemy.ext.asyncio import AsyncConnection

__all__ = [
    "SqlAuthSessionRepository",
    "SqlAuthorizationCodeRepository",
    "SqlConsentRepository",
    "SqlLaunchRepository",
    "SqlTransactionRepository",
]


def _json(value: object) -> dict[str, JsonValue]:
    return cast("dict[str, JsonValue]", value)


def _session(m: RowMapping) -> AuthSession:
    return AuthSession(
        id=m["id"],
        session_digest=m["session_digest"],
        user_id=m["user_id"],
        auth_time=m["auth_time"],
        amr=tuple(m["amr"]),
        created_at=m["created_at"],
        last_seen=m["last_seen"],
        idle_expires_at=m["idle_expires_at"],
        expires_at=m["expires_at"],
        ended_at=m["ended_at"],
    )


class SqlAuthSessionRepository:
    """Authorization sessions in ``fracm_auth_session``."""

    def __init__(self, connection: AsyncConnection) -> None:
        self._c = connection

    async def add(self, session: AuthSession) -> None:
        """Insert a session."""
        await self._c.execute(
            insert(session_t).values(
                id=session.id,
                session_digest=session.session_digest,
                user_id=session.user_id,
                auth_time=session.auth_time,
                amr=list(session.amr),
                created_at=session.created_at,
                last_seen=session.last_seen,
                idle_expires_at=session.idle_expires_at,
                expires_at=session.expires_at,
                ended_at=session.ended_at,
            )
        )

    async def find_active(self, digest: bytes, now: datetime) -> AuthSession | None:
        """Return the active session with this digest, or None."""
        result = await self._c.execute(
            select(session_t).where(
                session_t.c.session_digest == digest,
                session_t.c.ended_at.is_(None),
                session_t.c.idle_expires_at > now,
                session_t.c.expires_at > now,
            )
        )
        row = result.mappings().first()
        return None if row is None else _session(row)

    async def get(self, session_id: UUID) -> AuthSession | None:
        """Return the session by id."""
        result = await self._c.execute(select(session_t).where(session_t.c.id == session_id))
        row = result.mappings().first()
        return None if row is None else _session(row)

    async def touch(self, session_id: UUID, now: datetime, idle_expires_at: datetime) -> None:
        """Set ``last_seen`` and the idle expiry."""
        await self._c.execute(
            update(session_t)
            .where(session_t.c.id == session_id)
            .values(last_seen=now, idle_expires_at=idle_expires_at)
        )

    async def end(self, session_id: UUID, now: datetime) -> bool:
        """End the session if it is still open."""
        result = await self._c.execute(
            update(session_t)
            .where(session_t.c.id == session_id, session_t.c.ended_at.is_(None))
            .values(ended_at=now)
        )
        return result.rowcount == 1


def _tx(m: RowMapping) -> TransactionRecord:
    return TransactionRecord(
        id=m["id"],
        browser_digest=m["browser_digest"],
        client_id=m["client_id"],
        request=_json(m["request"]),
        status=cast("TransactionStatus", m["status"]),
        created_at=m["created_at"],
        expires_at=m["expires_at"],
        granted_scopes=m["granted_scopes"],
        context=None if m["context"] is None else _json(m["context"]),
        user_id=m["user_id"],
        session_id=m["session_id"],
    )


def _tx_values(tx: TransactionRecord) -> dict[str, object]:
    return {
        "id": tx.id,
        "browser_digest": tx.browser_digest,
        "client_id": tx.client_id,
        "request": tx.request,
        "status": tx.status,
        "created_at": tx.created_at,
        "expires_at": tx.expires_at,
        "granted_scopes": tx.granted_scopes,
        "context": tx.context,
        "user_id": tx.user_id,
        "session_id": tx.session_id,
    }


class SqlTransactionRepository:
    """Authorization transactions in ``fracm_authorization_transaction``."""

    def __init__(self, connection: AsyncConnection) -> None:
        self._c = connection

    async def add(self, tx: TransactionRecord) -> None:
        """Insert a transaction."""
        await self._c.execute(insert(tx_t).values(**_tx_values(tx)))

    async def get(self, tx_id: UUID) -> TransactionRecord | None:
        """Return the transaction, or None."""
        result = await self._c.execute(select(tx_t).where(tx_t.c.id == tx_id))
        row = result.mappings().first()
        return None if row is None else _tx(row)

    async def update(self, tx: TransactionRecord) -> None:
        """Replace the transaction."""
        await self._c.execute(update(tx_t).where(tx_t.c.id == tx.id).values(**_tx_values(tx)))

    async def delete(self, tx_id: UUID) -> None:
        """Delete the transaction."""
        await self._c.execute(delete(tx_t).where(tx_t.c.id == tx_id))

    async def purge_expired(self, now: datetime) -> int:
        """Delete expired transactions."""
        result = await self._c.execute(delete(tx_t).where(tx_t.c.expires_at <= now))
        return result.rowcount


def _launch(m: RowMapping) -> LaunchRecord:
    return LaunchRecord(
        id=m["id"],
        launch_digest=m["launch_digest"],
        client_id=m["client_id"],
        context=_json(m["context"]),
        created_at=m["created_at"],
        expires_at=m["expires_at"],
        user_id=m["user_id"],
        used_at=m["used_at"],
    )


class SqlLaunchRepository:
    """EHR launches in ``fracm_launch``."""

    def __init__(self, connection: AsyncConnection) -> None:
        self._c = connection

    async def add(self, launch: LaunchRecord) -> None:
        """Insert a launch."""
        await self._c.execute(
            insert(launch_t).values(
                id=launch.id,
                launch_digest=launch.launch_digest,
                client_id=launch.client_id,
                user_id=launch.user_id,
                context=launch.context,
                created_at=launch.created_at,
                expires_at=launch.expires_at,
                used_at=launch.used_at,
            )
        )

    async def consume_atomic(self, digest: bytes, now: datetime) -> AtomicResult[LaunchRecord]:
        """``UPDATE … SET used_at WHERE unused AND unexpired RETURNING *`` (data-model §5)."""
        result = await self._c.execute(
            update(launch_t)
            .where(
                launch_t.c.launch_digest == digest,
                launch_t.c.used_at.is_(None),
                launch_t.c.expires_at > now,
            )
            .values(used_at=now)
            .returning(*launch_t.c)
        )
        row = result.mappings().first()
        if row is not None:
            return AtomicResult("ok", _launch(row))
        existing = await self._c.execute(
            select(launch_t).where(
                launch_t.c.launch_digest == digest, launch_t.c.used_at.is_not(None)
            )
        )
        used = existing.mappings().first()
        return AtomicResult("not-found") if used is None else AtomicResult("replay", _launch(used))


def _code(m: RowMapping) -> AuthorizationCodeRecord:
    return AuthorizationCodeRecord(
        id=m["id"],
        code_digest=m["code_digest"],
        client_id=m["client_id"],
        redirect_uri=m["redirect_uri"],
        code_challenge=m["code_challenge"],
        aud=m["aud"],
        scopes=m["scopes"],
        context=_json(m["context"]),
        user_id=m["user_id"],
        session_id=m["session_id"],
        auth_time=m["auth_time"],
        created_at=m["created_at"],
        expires_at=m["expires_at"],
        requested_syntax=m["requested_syntax"],
        nonce=m["nonce"],
        used_at=m["used_at"],
    )


class SqlAuthorizationCodeRepository:
    """Authorization codes in ``fracm_authorization_code``."""

    def __init__(self, connection: AsyncConnection) -> None:
        self._c = connection

    async def add(self, code: AuthorizationCodeRecord) -> None:
        """Insert a code."""
        await self._c.execute(
            insert(code_t).values(
                id=code.id,
                code_digest=code.code_digest,
                client_id=code.client_id,
                redirect_uri=code.redirect_uri,
                code_challenge=code.code_challenge,
                aud=code.aud,
                scopes=code.scopes,
                requested_syntax=code.requested_syntax,
                context=code.context,
                user_id=code.user_id,
                session_id=code.session_id,
                auth_time=code.auth_time,
                nonce=code.nonce,
                created_at=code.created_at,
                expires_at=code.expires_at,
                used_at=code.used_at,
            )
        )

    async def redeem_atomic(
        self, digest: bytes, now: datetime
    ) -> AtomicResult[AuthorizationCodeRecord]:
        """Redeem once; a second redeem of a used code is a replay (data-model §5)."""
        result = await self._c.execute(
            update(code_t)
            .where(
                code_t.c.code_digest == digest,
                code_t.c.used_at.is_(None),
                code_t.c.expires_at > now,
            )
            .values(used_at=now)
            .returning(*code_t.c)
        )
        row = result.mappings().first()
        if row is not None:
            return AtomicResult("ok", _code(row))
        existing = await self._c.execute(
            select(code_t).where(code_t.c.code_digest == digest, code_t.c.used_at.is_not(None))
        )
        used = existing.mappings().first()
        return AtomicResult("not-found") if used is None else AtomicResult("replay", _code(used))


class SqlConsentRepository:
    """Remembered consent in ``fracm_consent``."""

    def __init__(self, connection: AsyncConnection) -> None:
        self._c = connection

    async def get(self, user_id: str, client_id: str) -> ConsentRecord | None:
        """Return the consent, or None."""
        result = await self._c.execute(
            select(consent_t).where(
                consent_t.c.user_id == user_id, consent_t.c.client_id == client_id
            )
        )
        m = result.mappings().first()
        if m is None:
            return None
        return ConsentRecord(
            user_id=m["user_id"],
            client_id=m["client_id"],
            scopes=m["scopes"],
            granted_at=m["granted_at"],
            expires_at=m["expires_at"],
        )

    async def put(self, consent: ConsentRecord) -> None:
        """Upsert the consent."""
        values = {
            "user_id": consent.user_id,
            "client_id": consent.client_id,
            "scopes": consent.scopes,
            "granted_at": consent.granted_at,
            "expires_at": consent.expires_at,
        }
        stmt = pg_insert(consent_t).values(**values)
        await self._c.execute(
            stmt.on_conflict_do_update(
                index_elements=[consent_t.c.user_id, consent_t.c.client_id],
                set_={
                    "scopes": stmt.excluded.scopes,
                    "granted_at": stmt.excluded.granted_at,
                    "expires_at": stmt.excluded.expires_at,
                },
            )
        )

    async def delete(self, user_id: str, client_id: str | None) -> int:
        """Delete one or all of a user's consents."""
        stmt = delete(consent_t).where(consent_t.c.user_id == user_id)
        if client_id is not None:
            stmt = stmt.where(consent_t.c.client_id == client_id)
        result = await self._c.execute(stmt)
        return result.rowcount

    async def delete_for_client(self, client_id: str) -> int:
        """Delete every user's consent for a client."""
        result = await self._c.execute(delete(consent_t).where(consent_t.c.client_id == client_id))
        return result.rowcount
