"""PostgreSQL repositories using SQLAlchemy Core on an ``AsyncConnection``.

Optimistic concurrency uses an explicit ``WHERE version = :expected`` with a row-count check
(FR-017). Initial access tokens are consumed with a single conditional ``UPDATE``, which is
atomic under concurrency.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from sqlalchemy import delete, insert, select, tuple_, update
from sqlalchemy.exc import IntegrityError

from fracm.appstate.model import StateCodeTrust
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
from fracm.db.tables import client as client_t
from fracm.scopes import ParseOptions, parse_scopes, render_scopes

if TYPE_CHECKING:
    from collections.abc import Mapping
    from datetime import datetime

    from pydantic import JsonValue
    from sqlalchemy import RowMapping
    from sqlalchemy.ext.asyncio import AsyncConnection

__all__ = ["SqlClientRepository"]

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
        "pre_authorized": client.pre_authorized,
        "app_state_trust": [t.to_json() for t in client.app_state_trust],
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
        pre_authorized=bool(m["pre_authorized"]),
        app_state_trust=tuple(
            StateCodeTrust.from_json(t)
            for t in cast("list[Mapping[str, JsonValue]]", m["app_state_trust"])
        ),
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
