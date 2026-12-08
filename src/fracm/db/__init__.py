"""PostgreSQL persistence for fracm: tables, repositories, sessions and migrations.

Example::

    engine = create_engine("postgresql+asyncpg://user:pw@db/app")
    await upgrade(engine)
    service = ClientService(settings=settings, sessions=session_provider(engine))
"""

from fracm.db.migrate import MigrationDriftError, alembic_config, check, downgrade, upgrade
from fracm.db.repositories import (
    SqlClientRepository,
    SqlInitialAccessTokenRepository,
    SqlRegistrationTokenRepository,
    SqlUnitOfWork,
)
from fracm.db.repositories.app_state import SqlAppStateStore
from fracm.db.repositories.brands import SqlBrandStore
from fracm.db.session import create_engine, session_provider
from fracm.db.tables import metadata

__all__ = [
    "MigrationDriftError",
    "SqlAppStateStore",
    "SqlBrandStore",
    "SqlClientRepository",
    "SqlInitialAccessTokenRepository",
    "SqlRegistrationTokenRepository",
    "SqlUnitOfWork",
    "alembic_config",
    "check",
    "create_engine",
    "downgrade",
    "metadata",
    "session_provider",
    "upgrade",
]
