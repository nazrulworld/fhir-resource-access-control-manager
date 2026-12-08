"""Server configuration for SMART discovery, the client registry and dynamic registration.

Settings are validated when they are constructed. An inconsistent configuration raises one
:class:`ConfigurationError` that lists every problem (FR-007).
"""

from fracm.config.capabilities import (
    CLIENT_CAPABILITIES,
    EXPERIMENTAL_CAPABILITIES,
    LAUNCH_CAPABILITIES,
    Capability,
    is_absolute_uri,
    parse_capability,
)
from fracm.config.errors import ConfigurationError
from fracm.config.settings import (
    APP_STATE_SUBJECT_TYPES,
    OPEN_PROFILE,
    SIGNING_ALGORITHMS,
    STANDARD_DISCOVERY_FIELDS,
    AppStateSettings,
    AssociatedEndpoint,
    AuthorizationServerSettings,
    BrandSeed,
    BrandSettings,
    FhirEndpointSettings,
    GuardEndpoint,
    GuardSettings,
    GuardValidation,
    JwksFetchSettings,
    KeySettings,
    PolicyProfile,
    RegistrationSettings,
    SessionSettings,
    TokenSettings,
    TrustedIssuer,
    UiSettings,
    normalize_base_url,
)

__all__ = [
    "APP_STATE_SUBJECT_TYPES",
    "CLIENT_CAPABILITIES",
    "EXPERIMENTAL_CAPABILITIES",
    "LAUNCH_CAPABILITIES",
    "OPEN_PROFILE",
    "SIGNING_ALGORITHMS",
    "STANDARD_DISCOVERY_FIELDS",
    "AppStateSettings",
    "AssociatedEndpoint",
    "AuthorizationServerSettings",
    "BrandSeed",
    "BrandSettings",
    "Capability",
    "ConfigurationError",
    "FhirEndpointSettings",
    "GuardEndpoint",
    "GuardSettings",
    "GuardValidation",
    "JwksFetchSettings",
    "KeySettings",
    "PolicyProfile",
    "RegistrationSettings",
    "SessionSettings",
    "TokenSettings",
    "TrustedIssuer",
    "UiSettings",
    "is_absolute_uri",
    "normalize_base_url",
    "parse_capability",
]
