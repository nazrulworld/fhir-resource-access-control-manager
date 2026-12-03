"""Resource servers: registered parties allowed to call the introspection endpoint (FR-008).

Each resource server is bound to the configured FHIR base URLs it serves and learns about
tokens for those audiences only (FR-008a). It authenticates with an opaque credential that
fracm issues; only the credential's SHA-256 digest is stored.
"""

from fracm.resource_servers.credentials import CREDENTIAL_PREFIX, parse_authorization
from fracm.resource_servers.errors import (
    ResourceServerAuthenticationError,
    ResourceServerConflict,
    ResourceServerNotFound,
    ResourceServerValidationCode,
    ResourceServerValidationError,
)
from fracm.resource_servers.model import (
    IssuedCredential,
    ResourceServer,
    ResourceServerDraft,
    ResourceServerStatus,
)
from fracm.resource_servers.service import (
    DEFAULT_GRACE,
    MAX_GRACE,
    ResourceServerAuthenticator,
    ResourceServerService,
)

__all__ = [
    "CREDENTIAL_PREFIX",
    "DEFAULT_GRACE",
    "MAX_GRACE",
    "IssuedCredential",
    "ResourceServer",
    "ResourceServerAuthenticationError",
    "ResourceServerAuthenticator",
    "ResourceServerConflict",
    "ResourceServerDraft",
    "ResourceServerNotFound",
    "ResourceServerService",
    "ResourceServerStatus",
    "ResourceServerValidationCode",
    "ResourceServerValidationError",
    "parse_authorization",
]
