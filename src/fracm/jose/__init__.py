"""JOSE helpers: client JWK Set validation, safe fetching, statements and key resolution.

:class:`~fracm.jose.resolver.ClientKeyResolver` depends on the client registry, so it is
imported from :mod:`fracm.jose.resolver` rather than from this package.
"""

from fracm.jose.cache_control import lifetime_from_headers
from fracm.jose.fetcher import (
    CachedKeySet,
    InMemoryKeySetCache,
    JwksFetcher,
    KeySetCache,
    KeysUnavailable,
)
from fracm.jose.jwks import (
    JwksValidationError,
    check_jwks_uri,
    key_fits_algorithm,
    validate_public_jwks,
)
from fracm.jose.network import SafeNetworkBackend, SafeTransport, UnsafeDestinationError
from fracm.jose.statements import (
    REGISTERED_CLAIMS,
    KeySetProvider,
    SoftwareStatementError,
    verify_software_statement,
)

__all__ = [
    "REGISTERED_CLAIMS",
    "CachedKeySet",
    "InMemoryKeySetCache",
    "JwksFetcher",
    "JwksValidationError",
    "KeySetCache",
    "KeySetProvider",
    "KeysUnavailable",
    "SafeNetworkBackend",
    "SafeTransport",
    "SoftwareStatementError",
    "UnsafeDestinationError",
    "check_jwks_uri",
    "key_fits_algorithm",
    "lifetime_from_headers",
    "validate_public_jwks",
    "verify_software_statement",
]
