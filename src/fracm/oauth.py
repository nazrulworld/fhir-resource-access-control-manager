"""OAuth 2.0 vocabulary shared by configuration, the client registry and registration.

These enums live in their own module so that ``fracm.config`` and ``fracm.clients`` can both use
them without importing each other.
"""

from __future__ import annotations

from enum import StrEnum

__all__ = ["ClientType", "GrantType", "TokenEndpointAuthMethod"]


class ClientType(StrEnum):
    """SMART client types (the ``client-*.html`` pages of the IG)."""

    PUBLIC = "public"
    """No client authentication (``client-public``)."""
    CONFIDENTIAL_SYMMETRIC = "confidential-symmetric"
    """Shared secret (``client-confidential-symmetric``)."""
    CONFIDENTIAL_ASYMMETRIC = "confidential-asymmetric"
    """Private key JWT (``client-confidential-asymmetric``)."""


class TokenEndpointAuthMethod(StrEnum):
    """Token endpoint client authentication methods (RFC 7591 §2, RFC 7523)."""

    NONE = "none"
    CLIENT_SECRET_BASIC = "client_secret_basic"
    CLIENT_SECRET_POST = "client_secret_post"
    PRIVATE_KEY_JWT = "private_key_jwt"


class GrantType(StrEnum):
    """OAuth grant types that SMART uses."""

    AUTHORIZATION_CODE = "authorization_code"
    REFRESH_TOKEN = "refresh_token"
    CLIENT_CREDENTIALS = "client_credentials"


AUTH_METHODS_BY_TYPE: dict[ClientType, frozenset[TokenEndpointAuthMethod]] = {
    ClientType.PUBLIC: frozenset({TokenEndpointAuthMethod.NONE}),
    ClientType.CONFIDENTIAL_SYMMETRIC: frozenset(
        {TokenEndpointAuthMethod.CLIENT_SECRET_BASIC, TokenEndpointAuthMethod.CLIENT_SECRET_POST}
    ),
    ClientType.CONFIDENTIAL_ASYMMETRIC: frozenset({TokenEndpointAuthMethod.PRIVATE_KEY_JWT}),
}
"""The token endpoint auth methods allowed for each client type (FR-012)."""
