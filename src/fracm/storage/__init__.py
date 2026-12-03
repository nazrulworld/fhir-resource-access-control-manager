"""Storage: unit-of-work and repository Protocols, record types, and the in-memory backend.

This neutral layer sits beneath the client registry, the authorization server and the token
services, so none of them has to import another to share storage.
"""

from fracm.storage.errors import ClientConflictError, DuplicateClientError
from fracm.storage.memory import InMemorySessionProvider, InMemoryStore
from fracm.storage.ports import (
    ClientEventListener,
    ClientRepository,
    Clock,
    InitialAccessToken,
    InitialAccessTokenRepository,
    RegistrationTokenRepository,
    SessionProvider,
    SystemClock,
    UnitOfWork,
)

__all__ = [
    "ClientConflictError",
    "ClientEventListener",
    "ClientRepository",
    "Clock",
    "DuplicateClientError",
    "InMemorySessionProvider",
    "InMemoryStore",
    "InitialAccessToken",
    "InitialAccessTokenRepository",
    "RegistrationTokenRepository",
    "SessionProvider",
    "SystemClock",
    "UnitOfWork",
]
