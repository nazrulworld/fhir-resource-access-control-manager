"""The SQL unit of work: every repository bound to one connection."""

from __future__ import annotations

from typing import TYPE_CHECKING

from fracm.db.repositories.authz import (
    SqlAuthorizationCodeRepository,
    SqlAuthSessionRepository,
    SqlConsentRepository,
    SqlLaunchRepository,
    SqlTransactionRepository,
)
from fracm.db.repositories.clients import SqlClientRepository
from fracm.db.repositories.keys import SqlSigningKeyRepository
from fracm.db.repositories.registration import (
    SqlInitialAccessTokenRepository,
    SqlRegistrationTokenRepository,
)
from fracm.db.repositories.resource_servers import SqlResourceServerRepository
from fracm.db.repositories.tokens import (
    SqlAccessTokenRepository,
    SqlAssertionJtiRepository,
    SqlRefreshTokenRepository,
)

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncConnection

__all__ = ["SqlUnitOfWork"]


class SqlUnitOfWork:
    """The repositories bound to one connection and transaction."""

    def __init__(self, connection: AsyncConnection) -> None:
        self.clients = SqlClientRepository(connection)
        self.initial_access_tokens = SqlInitialAccessTokenRepository(connection)
        self.registration_tokens = SqlRegistrationTokenRepository(connection)
        self.signing_keys = SqlSigningKeyRepository(connection)
        self.auth_sessions = SqlAuthSessionRepository(connection)
        self.transactions = SqlTransactionRepository(connection)
        self.launches = SqlLaunchRepository(connection)
        self.codes = SqlAuthorizationCodeRepository(connection)
        self.access_tokens = SqlAccessTokenRepository(connection)
        self.refresh_tokens = SqlRefreshTokenRepository(connection)
        self.assertion_jtis = SqlAssertionJtiRepository(connection)
        self.consents = SqlConsentRepository(connection)
        self.resource_servers = SqlResourceServerRepository(connection)
