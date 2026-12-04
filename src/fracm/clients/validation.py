"""Validation of client registrations (FR-012, spec Edge Cases, data-model.md §2).

:func:`validate_client` collects **every** issue and raises one :class:`ClientValidationError`.
The administrative API and dynamic registration both use it.
"""

from __future__ import annotations

import ipaddress
import re
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Final, cast
from urllib.parse import urlsplit

from fracm.clients.model import Client, ClientDraft, ClientStatus, RegistrationOrigin
from fracm.clients.secrets import generate_client_id
from fracm.config import normalize_base_url
from fracm.errors import FracmError
from fracm.fhir import is_resource_type
from fracm.jose import JwksValidationError, check_jwks_uri, validate_public_jwks
from fracm.oauth import AUTH_METHODS_BY_TYPE, ClientType, GrantType, TokenEndpointAuthMethod
from fracm.scopes import (
    ParseOptions,
    ResourceScope,
    ScopeContext,
    ScopeSet,
    canonicalize,
    parse_scopes,
)

if TYPE_CHECKING:
    from datetime import datetime

    from fracm.config import AuthorizationServerSettings, FhirEndpointSettings

__all__ = [
    "MAX_CONTACTS",
    "MAX_NAME_LENGTH",
    "REDIRECT_CODES",
    "ClientValidationCode",
    "ClientValidationError",
    "ClientValidationIssue",
    "redirect_uri_problem",
    "validate_client",
]

MAX_NAME_LENGTH: Final = 200
MAX_CONTACTS: Final = 10
CLIENT_ID_PATTERN: Final = re.compile(r"[A-Za-z0-9._~-]{1,255}")
URI_METADATA: Final = ("logo_uri", "client_uri", "policy_uri", "tos_uri")
_LOOPBACK_NAMES: Final = frozenset({"localhost"})
_DEFAULT_AUTH: Final = {
    ClientType.PUBLIC: TokenEndpointAuthMethod.NONE,
    ClientType.CONFIDENTIAL_SYMMETRIC: TokenEndpointAuthMethod.CLIENT_SECRET_BASIC,
    ClientType.CONFIDENTIAL_ASYMMETRIC: TokenEndpointAuthMethod.PRIVATE_KEY_JWT,
}


class ClientValidationCode(StrEnum):
    """Stable, machine-readable reasons for rejecting a client (public contract)."""

    INVALID_REDIRECT_URI = "invalid-redirect-uri"
    REDIRECT_URI_FRAGMENT = "redirect-uri-fragment"
    REDIRECT_URI_INSECURE = "redirect-uri-insecure"
    REDIRECT_URI_WILDCARD = "redirect-uri-wildcard"
    MISSING_REDIRECT_URI = "missing-redirect-uri"
    INVALID_GRANT_TYPE = "invalid-grant-type"
    GRANT_TYPE_COMBINATION = "grant-type-combination"
    AUTH_METHOD_MISMATCH = "auth-method-mismatch"
    AUTH_METHOD_NOT_SUPPORTED = "auth-method-not-supported"
    BACKEND_REQUIRES_ASYMMETRIC = "backend-requires-asymmetric"
    BACKEND_SCOPE_NOT_SYSTEM = "backend-scope-not-system"
    JWKS_AND_JWKS_URI = "jwks-and-jwks-uri"
    MISSING_KEYS = "missing-keys"
    KEYS_NOT_ALLOWED = "keys-not-allowed"
    INVALID_JWKS = "invalid-jwks"
    PRIVATE_KEY_MATERIAL = "private-key-material"
    WEAK_KEY = "weak-key"
    UNSUPPORTED_KEY_TYPE = "unsupported-key-type"
    DUPLICATE_KID = "duplicate-kid"
    MISSING_KID = "missing-kid"
    NO_USABLE_KEY = "no-usable-key"
    UNSAFE_JWKS_URI = "unsafe-jwks-uri"
    INVALID_SIGNING_ALG = "invalid-signing-alg"
    INVALID_SCOPE = "invalid-scope"
    INVALID_AUDIENCE = "invalid-audience"
    INVALID_LAUNCH_URI = "invalid-launch-uri"
    INVALID_METADATA_URI = "invalid-metadata-uri"
    INVALID_CLIENT_ID = "invalid-client-id"
    DUPLICATE_CLIENT_ID = "duplicate-client-id"
    CLIENT_TYPE_IMMUTABLE = "client-type-immutable"
    FIELD_TOO_LONG = "field-too-long"
    INVALID_FIELD = "invalid-field"
    MISSING_REQUIRED_FIELD = "missing-required-field"


REDIRECT_CODES: Final = frozenset(
    {
        ClientValidationCode.INVALID_REDIRECT_URI,
        ClientValidationCode.REDIRECT_URI_FRAGMENT,
        ClientValidationCode.REDIRECT_URI_INSECURE,
        ClientValidationCode.REDIRECT_URI_WILDCARD,
        ClientValidationCode.MISSING_REDIRECT_URI,
    }
)
"""Codes that RFC 7591 reports as ``invalid_redirect_uri``."""


@dataclass(frozen=True, slots=True)
class ClientValidationIssue:
    """One problem with a client registration."""

    field: str
    code: ClientValidationCode
    message: str


class ClientValidationError(FracmError, ValueError):
    """A client registration was rejected. ``issues`` lists every problem found."""

    def __init__(self, issues: tuple[ClientValidationIssue, ...]) -> None:
        super().__init__("; ".join(f"{i.field}: {i.code}" for i in issues))
        self.issues = issues


def _is_loopback(host: str) -> bool:
    if host in _LOOPBACK_NAMES:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def redirect_uri_problem(uri: str) -> ClientValidationCode | None:
    """Return why ``uri`` is not an acceptable redirect URI, or None if it is acceptable.

    Accepted forms are ``https`` URLs, ``http`` loopback URLs (native and development apps),
    and reverse-domain private-use schemes for native apps (RFC 8252 §7).
    """
    if "*" in uri:
        return ClientValidationCode.REDIRECT_URI_WILDCARD
    parts = urlsplit(uri)
    if not parts.scheme:
        return ClientValidationCode.INVALID_REDIRECT_URI
    if parts.fragment or uri.endswith("#"):
        return ClientValidationCode.REDIRECT_URI_FRAGMENT
    scheme = parts.scheme.lower()
    if scheme in {"http", "https"}:
        if not parts.netloc:
            return ClientValidationCode.INVALID_REDIRECT_URI
        if scheme == "http" and not _is_loopback(parts.hostname or ""):
            return ClientValidationCode.REDIRECT_URI_INSECURE
        return None
    if "." in scheme:
        return None
    return ClientValidationCode.INVALID_REDIRECT_URI


def _https_or_loopback(uri: str) -> bool:
    parts = urlsplit(uri)
    if parts.scheme == "https" and parts.netloc:
        return True
    return parts.scheme == "http" and _is_loopback(parts.hostname or "")


class _Collector:
    def __init__(self) -> None:
        self.issues: list[ClientValidationIssue] = []

    def add(self, field: str, code: ClientValidationCode, message: str) -> None:
        self.issues.append(ClientValidationIssue(field, code, message))


def _grant_types(draft: ClientDraft, out: _Collector) -> frozenset[GrantType]:
    grants: set[GrantType] = set()
    for value in draft.grant_types:
        try:
            grants.add(GrantType(value))
        except ValueError:
            out.add("grant_types", ClientValidationCode.INVALID_GRANT_TYPE, f"unknown {value!r}")
    if not draft.grant_types:
        out.add("grant_types", ClientValidationCode.GRANT_TYPE_COMBINATION, "no grant types")
    if GrantType.REFRESH_TOKEN in grants and GrantType.AUTHORIZATION_CODE not in grants:
        out.add(
            "grant_types",
            ClientValidationCode.GRANT_TYPE_COMBINATION,
            "refresh_token requires authorization_code",
        )
    if (
        GrantType.CLIENT_CREDENTIALS in grants
        and draft.client_type is not ClientType.CONFIDENTIAL_ASYMMETRIC
    ):
        out.add(
            "grant_types",
            ClientValidationCode.BACKEND_REQUIRES_ASYMMETRIC,
            "client_credentials requires an asymmetric (private_key_jwt) client",
        )
    if GrantType.AUTHORIZATION_CODE in grants and not draft.redirect_uris:
        out.add(
            "redirect_uris",
            ClientValidationCode.MISSING_REDIRECT_URI,
            "authorization_code requires at least one redirect URI",
        )
    return frozenset(grants)


def _redirects_and_uris(draft: ClientDraft, out: _Collector) -> None:
    for uri in draft.redirect_uris:
        problem = redirect_uri_problem(uri)
        if problem is not None:
            out.add("redirect_uris", problem, f"unacceptable redirect URI {uri!r}")
    if draft.launch_uri is not None and not _https_or_loopback(draft.launch_uri):
        out.add("launch_uri", ClientValidationCode.INVALID_LAUNCH_URI, "launch_uri must be https")
    for key, value in draft.metadata.items():
        if key.split("#", 1)[0] in URI_METADATA and not (
            isinstance(value, str) and _https_or_loopback(value)
        ):
            out.add(key, ClientValidationCode.INVALID_METADATA_URI, f"{key} must be an https URL")


def _names_and_contacts(draft: ClientDraft, out: _Collector) -> None:
    names: dict[str, object] = {"client_name": draft.client_name}
    names.update({k: v for k, v in draft.metadata.items() if k.startswith("client_name#")})
    for key, value in names.items():
        if value is None:
            continue
        if not isinstance(value, str):
            out.add(key, ClientValidationCode.INVALID_FIELD, f"{key} must be a string")
        elif len(value) > MAX_NAME_LENGTH:
            out.add(key, ClientValidationCode.FIELD_TOO_LONG, f"{key} exceeds {MAX_NAME_LENGTH}")
    contacts = draft.metadata.get("contacts")
    if contacts is not None:
        if not isinstance(contacts, list) or not all(
            isinstance(c, str) for c in cast("list[object]", contacts)
        ):
            out.add("contacts", ClientValidationCode.INVALID_FIELD, "contacts must be strings")
        elif len(contacts) > MAX_CONTACTS:
            out.add("contacts", ClientValidationCode.FIELD_TOO_LONG, "at most 10 contacts")


def _auth_method(
    draft: ClientDraft,
    endpoints: tuple[FhirEndpointSettings, ...],
    settings: AuthorizationServerSettings,
    out: _Collector,
) -> TokenEndpointAuthMethod:
    method = draft.token_endpoint_auth_method or _DEFAULT_AUTH[draft.client_type]
    if method not in AUTH_METHODS_BY_TYPE[draft.client_type]:
        out.add(
            "token_endpoint_auth_method",
            ClientValidationCode.AUTH_METHOD_MISMATCH,
            f"{method} is not allowed for a {draft.client_type} client",
        )
        return method
    for endpoint in endpoints:
        if method not in settings.token_endpoint_auth_methods_supported(endpoint):
            out.add(
                "token_endpoint_auth_method",
                ClientValidationCode.AUTH_METHOD_NOT_SUPPORTED,
                f"{method} is not advertised for {endpoint.base_url}",
            )
    return method


def _keys(draft: ClientDraft, settings: AuthorizationServerSettings, out: _Collector) -> None:
    has_inline, has_uri = draft.jwks is not None, draft.jwks_uri is not None
    if draft.client_type is not ClientType.CONFIDENTIAL_ASYMMETRIC:
        if has_inline or has_uri:
            out.add(
                "jwks", ClientValidationCode.KEYS_NOT_ALLOWED, "only asymmetric clients have keys"
            )
        return
    algs = settings.token_endpoint_auth_signing_alg_values_supported
    if draft.token_endpoint_auth_signing_alg is not None:
        if draft.token_endpoint_auth_signing_alg not in algs:
            out.add(
                "token_endpoint_auth_signing_alg",
                ClientValidationCode.INVALID_SIGNING_ALG,
                "the algorithm is not advertised by the server",
            )
            return
        algs = (draft.token_endpoint_auth_signing_alg,)
    if has_inline and has_uri:
        out.add("jwks", ClientValidationCode.JWKS_AND_JWKS_URI, "send jwks or jwks_uri, not both")
        return
    try:
        if draft.jwks_uri is not None:
            check_jwks_uri(
                draft.jwks_uri,
                allow_private_networks=settings.jwks_fetch.allow_private_networks,
            )
        elif draft.jwks is not None:
            validate_public_jwks(draft.jwks, allowed_algs=algs)
        else:
            out.add("jwks", ClientValidationCode.MISSING_KEYS, "jwks or jwks_uri is required")
    except JwksValidationError as exc:
        field = "jwks_uri" if draft.jwks_uri is not None else "jwks"
        out.add(field, ClientValidationCode(exc.code), exc.message)


def _audiences(
    draft: ClientDraft, settings: AuthorizationServerSettings, out: _Collector
) -> tuple[frozenset[str], tuple[FhirEndpointSettings, ...]]:
    audiences = frozenset(normalize_base_url(a) for a in draft.allowed_audiences)
    endpoints: list[FhirEndpointSettings] = []
    for audience in sorted(audiences):
        endpoint = settings.endpoint_for(audience)
        if endpoint is None:
            out.add(
                "allowed_audiences",
                ClientValidationCode.INVALID_AUDIENCE,
                f"{audience!r} is not a configured FHIR base URL",
            )
        else:
            endpoints.append(endpoint)
    return audiences, tuple(endpoints) if audiences else settings.endpoints


def _scopes(
    draft: ClientDraft,
    grants: frozenset[GrantType],
    endpoints: tuple[FhirEndpointSettings, ...],
    settings: AuthorizationServerSettings,
    out: _Collector,
) -> ScopeSet:
    parsed = parse_scopes(draft.scope, options=ParseOptions(validate_resource_types=False))
    for issue in parsed.errors:
        out.add("scope", ClientValidationCode.INVALID_SCOPE, f"{issue.token!r}: {issue.code}")
    versions = {e.fhir_version for e in endpoints}
    for scope in parsed.resource_scopes():
        if not scope.is_wildcard and not any(
            is_resource_type(scope.resource_type, v) for v in versions
        ):
            out.add(
                "scope",
                ClientValidationCode.INVALID_SCOPE,
                f"{scope.raw!r}: unknown resource type for the client's FHIR endpoints",
            )
    if GrantType.CLIENT_CREDENTIALS in grants and not settings.allow_non_system_scopes_for_backend:
        for scope in parsed.resource_scopes():
            if scope.context is not ScopeContext.SYSTEM:
                out.add(
                    "scope",
                    ClientValidationCode.BACKEND_SCOPE_NOT_SYSTEM,
                    f"backend services may only hold system/ scopes, not {scope.raw!r}",
                )
    valid = frozenset(
        s
        for s in parsed
        if not isinstance(s, ResourceScope)
        or s.is_wildcard
        or any(is_resource_type(s.resource_type, v) for v in versions)
    )
    return canonicalize(ScopeSet(valid))


def validate_client(
    draft: ClientDraft,
    settings: AuthorizationServerSettings,
    *,
    now: datetime,
    origin: RegistrationOrigin = RegistrationOrigin.ADMINISTRATIVE,
    created_at: datetime | None = None,
    version: int = 1,
    secret_expires_at: datetime | None = None,
) -> Client:
    """Validate ``draft`` against SMART and OAuth rules and return the normalised client.

    Args:
        draft: The requested registration.
        settings: The server settings (advertised methods, algorithms, endpoints).
        now: The current time, used for ``updated_at`` and as the default ``created_at``.
        origin: How the client is being registered.
        created_at: The original creation time, when replacing an existing client.
        version: The version to give the validated client.
        secret_expires_at: The expiry of the client's current secret, if any.

    Returns:
        The validated client. Allowed scopes are canonical (feature 001), audiences are
        normalised, and a ``client_id`` is generated when none was supplied.

    Raises:
        ClientValidationError: Listing every problem found.
    """
    out = _Collector()
    client_id = draft.client_id if draft.client_id is not None else generate_client_id()
    if not CLIENT_ID_PATTERN.fullmatch(client_id):
        out.add("client_id", ClientValidationCode.INVALID_CLIENT_ID, "use [A-Za-z0-9._~-]{1,255}")
    grants = _grant_types(draft, out)
    _redirects_and_uris(draft, out)
    _names_and_contacts(draft, out)
    audiences, endpoints = _audiences(draft, settings, out)
    method = _auth_method(draft, endpoints, settings, out)
    _keys(draft, settings, out)
    scopes = _scopes(draft, grants, endpoints, settings, out)
    if out.issues:
        raise ClientValidationError(tuple(out.issues))
    return Client(
        client_id=client_id,
        client_type=draft.client_type,
        token_endpoint_auth_method=method,
        grant_types=grants,
        redirect_uris=tuple(draft.redirect_uris),
        launch_uri=draft.launch_uri,
        allowed_scopes=scopes,
        allowed_audiences=audiences,
        jwks_uri=draft.jwks_uri,
        jwks=dict(draft.jwks) if isinstance(draft.jwks, Mapping) else None,
        token_endpoint_auth_signing_alg=draft.token_endpoint_auth_signing_alg,
        client_name=draft.client_name,
        pre_authorized=draft.pre_authorized,
        app_state_trust=draft.app_state_trust,
        metadata=dict(draft.metadata),
        status=ClientStatus(draft.status),
        origin=origin,
        created_at=created_at or now,
        updated_at=now,
        version=version,
        secret_expires_at=secret_expires_at,
    )
