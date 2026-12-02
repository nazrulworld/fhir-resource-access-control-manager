"""The administrative HTTP API for the client registry."""

from fracm.admin.router import AdminAuthorizer, admin_router
from fracm.admin.schemas import (
    AdminPrincipal,
    ClientCreated,
    ClientPage,
    ClientView,
    InitialAccessTokenCreate,
    InitialAccessTokenIssued,
    InitialAccessTokenView,
    RotateSecretRequest,
    RotateSecretResponse,
)

__all__ = [
    "AdminAuthorizer",
    "AdminPrincipal",
    "ClientCreated",
    "ClientPage",
    "ClientView",
    "InitialAccessTokenCreate",
    "InitialAccessTokenIssued",
    "InitialAccessTokenView",
    "RotateSecretRequest",
    "RotateSecretResponse",
    "admin_router",
]
