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

    from fracm.brands.model import Identifier
    from fracm.config import AuthorizationServerSettings, FhirEndpointSettings

__all__ = ["build_smart_configuration"]


def _brand_fields(
    endpoint: FhirEndpointSettings, link: tuple[str, Identifier | None] | None
) -> dict[str, object]:
    if link is None:
        identifier = endpoint.user_access_brand_identifier
        return {
            "user_access_brand_bundle": endpoint.user_access_brand_bundle,
            "user_access_brand_identifier": None if identifier is None else dict(identifier),
        }
    url, ident = link
    fields: dict[str, object] = {"user_access_brand_bundle": url}
    if ident is not None:
        value: dict[str, str] = {} if ident.system is None else {"system": ident.system}
        value["value"] = ident.value
        fields["user_access_brand_identifier"] = value
    return fields


def build_smart_configuration(
    settings: AuthorizationServerSettings,
    endpoint: FhirEndpointSettings,
    *,
    brand_link: tuple[str, Identifier | None] | None = None,
) -> dict[str, JsonValue]:
    """Return the discovery document for ``endpoint`` as JSON-compatible data (FR-010).

    ``brand_link`` is the endpoint's link to a Brand Bundle served by fracm (feature 008
    FR-022): ``(bundle URL, primary brand identifier)``. When given, it fills
    ``user_access_brand_bundle`` and ``user_access_brand_identifier``; otherwise the static
    settings fields are used, for bundles published elsewhere (FR-026).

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
        **_brand_fields(endpoint, brand_link),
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
