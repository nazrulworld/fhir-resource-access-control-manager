"""PostgreSQL repository for signing keys."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from sqlalchemy import func, insert, select, update

from fracm.db.tables import signing_key as key_t
from fracm.storage.records import KeyStatus, StoredSigningKey

if TYPE_CHECKING:
    from pydantic import JsonValue
    from sqlalchemy import RowMapping
    from sqlalchemy.ext.asyncio import AsyncConnection

__all__ = ["ROTATION_LOCK_ID", "SqlSigningKeyRepository"]

ROTATION_LOCK_ID = 0x6672_6163_6D6B_6579 & 0x7FFF_FFFF_FFFF_FFFF
"""The transaction-scoped advisory lock serialising key rotation (``"fracmkey"``)."""


def _row(m: RowMapping) -> StoredSigningKey:
    return StoredSigningKey(
        kid=m["kid"],
        alg=m["alg"],
        status=cast("KeyStatus", m["status"]),
        public_jwk=cast("dict[str, JsonValue]", m["public_jwk"]),
        encrypted_private_key=m["encrypted_private_key"],
        nonce=m["nonce"],
        master_key_id=m["master_key_id"],
        created_at=m["created_at"],
        activated_at=m["activated_at"],
        demoted_at=m["demoted_at"],
        retire_after=m["retire_after"],
    )


def _values(key: StoredSigningKey) -> dict[str, object]:
    return {
        "kid": key.kid,
        "alg": key.alg,
        "status": key.status,
        "public_jwk": key.public_jwk,
        "encrypted_private_key": key.encrypted_private_key,
        "nonce": key.nonce,
        "master_key_id": key.master_key_id,
        "created_at": key.created_at,
        "activated_at": key.activated_at,
        "demoted_at": key.demoted_at,
        "retire_after": key.retire_after,
    }


class SqlSigningKeyRepository:
    """Signing keys in ``fracm_signing_key``."""

    def __init__(self, connection: AsyncConnection) -> None:
        self._c = connection

    async def lock_rotation(self) -> None:
        """Take ``pg_advisory_xact_lock``; it is released when the transaction ends."""
        await self._c.execute(select(func.pg_advisory_xact_lock(ROTATION_LOCK_ID)))

    async def list(self) -> list[StoredSigningKey]:
        """Return every key, oldest first."""
        result = await self._c.execute(select(key_t).order_by(key_t.c.created_at, key_t.c.kid))
        return [_row(m) for m in result.mappings()]

    async def add(self, key: StoredSigningKey) -> None:
        """Insert a key."""
        await self._c.execute(insert(key_t).values(**_values(key)))

    async def update(self, key: StoredSigningKey) -> None:
        """Replace the key with the same ``kid``."""
        await self._c.execute(update(key_t).where(key_t.c.kid == key.kid).values(**_values(key)))
