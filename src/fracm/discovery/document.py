"""Build the SMART configuration document (SMART App Launch v2.2.0, conformance.html).

Example:
    >>> from fracm.config import AuthorizationServerSettings, FhirEndpointSettings
    >>> settings = AuthorizationServerSettings(
    ...     token_endpoint="https://auth.example.org/token",
    ...     capabilities={"client-public"},
    ...     endpoints=[FhirEndpointSettings(base_url="https://ehr.example.org/fhir")],
    ... )
    >>> doc = build_smart_configuration(settings, settings.endpoints[0])
    >>> doc["code_challenge_methods_supported"]
    ['S256']
"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from fracm.config.capabilities import LAUNCH_CAPABILITIES, Capability
from fracm.oauth import TokenEndpointAuthMethod
from fracm.scopes import render_scopes

if TYPE_CHECKING:
    from pydantic import JsonValue

    from fracm.config import AuthorizationServerSettings, FhirEndpointSettings

__all__ = ["build_smart_configuration"]


def build_smart_configuration(
    settings: AuthorizationServerSettings, endpoint: FhirEndpointSettings
) -> dict[str, JsonValue]:
    """Return the discovery document for ``endpoint`` as JSON-compatible data (FR-010).

    Fields that are not configured are omitted, never written as ``null`` (FR-004). Arrays are
    sorted so that the document and its ETag are deterministic. The one exception is
    ``scopes_supported``, which uses the canonical scope order from :mod:`fracm.scopes`.
    Integrator extension fields are merged last; settings validation already guarantees they
    do not collide with standard fields.
    """
    auth_methods = settings.token_endpoint_auth_methods_supported(endpoint)
    capabilities = set(settings.effective_capabilities(endpoint))
    authorizes = settings.authorization_endpoint is not None and bool(
        capabilities & LAUNCH_CAPABILITIES
    )
    if authorizes:
        # fracm's authorization endpoint accepts POST (feature 003, app-launch.html).
        capabilities.add(Capability.AUTHORIZE_POST.value)
    doc: dict[str, object] = {
        "issuer": settings.issuer,
        "jwks_uri": settings.jwks_uri,
        "authorization_endpoint": settings.authorization_endpoint,
        "grant_types_supported": list(settings.grant_types_supported(endpoint)),
        "token_endpoint": settings.token_endpoint,
        "token_endpoint_auth_methods_supported": list(auth_methods) or None,
        "token_endpoint_auth_signing_alg_values_supported": (
            sorted(settings.token_endpoint_auth_signing_alg_values_supported)
            if TokenEndpointAuthMethod.PRIVATE_KEY_JWT in auth_methods
            else None
        ),
        "registration_endpoint": (
            settings.registration_endpoint if settings.registration.enabled else None
        ),
        "associated_endpoints": [
            {"url": a.url, "capabilities": sorted(a.capabilities)}
            for a in settings.associated_endpoints(endpoint)
        ]
        or None,
        "user_access_brand_bundle": endpoint.user_access_brand_bundle,
        "user_access_brand_identifier": (
            dict(endpoint.user_access_brand_identifier)
            if endpoint.user_access_brand_identifier is not None
            else None
        ),
        "scopes_supported": (
            render_scopes(endpoint.scopes_supported).split()
            if endpoint.scopes_supported is not None
            else None
        ),
        "response_types_supported": sorted(settings.response_types_supported),
        "management_endpoint": settings.management_endpoint,
        "introspection_endpoint": settings.introspection_endpoint,
        "revocation_endpoint": settings.revocation_endpoint,
        "capabilities": sorted(capabilities),
        "code_challenge_methods_supported": list(settings.code_challenge_methods_supported),
        # RFC 9207: authorization responses carry ``iss``.
        "authorization_response_iss_parameter_supported": True if authorizes else None,
    }
    result = cast("dict[str, JsonValue]", {k: v for k, v in doc.items() if v is not None})
    result.update(endpoint.extensions)
    return result
