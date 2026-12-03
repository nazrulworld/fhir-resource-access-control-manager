"""The client credentials grant for SMART backend services (backend-services.html; R3-R5).

Client authentication has already happened when :meth:`ClientCredentialsGrant.handle` runs:
:class:`~fracm.token_endpoint.ClientAuthenticator` verified the ``private_key_jwt`` assertion
(algorithm, key, ``aud``, ``exp`` horizon, ``jti`` replay). This module decides *what* the
authenticated backend service receives.
"""

from __future__ import annotations

from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from fracm.authz.errors import TokenEndpointError
from fracm.authz.events import AuthorizationEvent, AuthorizationEventType, dispatch
from fracm.config.capabilities import Capability
from fracm.config.settings import normalize_base_url
from fracm.oauth import GrantType, TokenEndpointAuthMethod
from fracm.scopes import (
    IdentityScope,
    InvalidScopeError,
    LaunchScope,
    NegotiationOptions,
    NegotiationPolicy,
    RefreshScope,
    ResourceScope,
    ScopeContext,
    ScopeSet,
    negotiate,
)
from fracm.storage.ports import SystemClock

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from fracm.authz.events import AuthorizationEventListener
    from fracm.clients.model import Client
    from fracm.config import AuthorizationServerSettings, FhirEndpointSettings
    from fracm.scopes import Scope
    from fracm.storage.ports import Clock
    from fracm.tokens import IssuedTokens, TokenService

__all__ = ["ClientCredentialsGrant", "backend_scopes"]


def backend_scopes(scopes: ScopeSet, *, allow_non_system: bool) -> tuple[ScopeSet, bool]:
    """Remove what a backend service may never hold (FR-004; backend-services.html#scopes).

    Launch, identity and refresh scopes need a user or a browser and are always removed.
    ``patient/`` and ``user/`` resource scopes are removed unless the deployment opted in with
    ``allow_non_system_scopes_for_backend``.

    Returns:
        The remaining scopes and whether anything was removed.
    """

    def allowed(scope: Scope) -> bool:
        if isinstance(scope, LaunchScope | IdentityScope | RefreshScope):
            return False
        if isinstance(scope, ResourceScope) and scope.context is not ScopeContext.SYSTEM:
            return allow_non_system
        return True

    kept = [s for s in scopes if allowed(s)]
    return ScopeSet(frozenset(kept), (), scopes.requested_syntax), len(kept) != len(scopes)


class ClientCredentialsGrant:
    """Issues backend-service access tokens (``grant_type=client_credentials``).

    Args:
        settings: The server settings.
        tokens: Mints and records the access token.
        negotiation_policy: Lenient (default) narrows the request; strict rejects any request
            that cannot be granted exactly as asked (``invalid_scope``).
        events: Receive a ``TOKEN_ISSUED`` event per token.
        clock: The time source for events.
    """

    def __init__(
        self,
        *,
        settings: AuthorizationServerSettings,
        tokens: TokenService,
        negotiation_policy: NegotiationPolicy = NegotiationPolicy.LENIENT,
        events: Sequence[AuthorizationEventListener] = (),
        clock: Clock | None = None,
    ) -> None:
        self._settings = settings
        self._tokens = tokens
        self._policy = negotiation_policy
        self._events = tuple(events)
        self._clock = clock or SystemClock()

    async def handle(self, form: Mapping[str, str], client: Client) -> IssuedTokens:
        """Run the grant for an authenticated client (research R3 order).

        Raises:
            TokenEndpointError: ``unsupported_grant_type``, ``unauthorized_client``,
                ``invalid_request``, ``invalid_target`` or ``invalid_scope``.
        """
        if not self._settings.backend_services_enabled:
            raise TokenEndpointError(
                "unsupported_grant_type", "backend services are not enabled on this server"
            )
        if GrantType.CLIENT_CREDENTIALS not in client.grant_types:
            raise TokenEndpointError(
                "unauthorized_client", "the client may not use the client credentials grant"
            )
        if client.token_endpoint_auth_method is not TokenEndpointAuthMethod.PRIVATE_KEY_JWT:
            # Registration already forbids this; never let a shared secret obtain a token.
            raise TokenEndpointError(
                "unauthorized_client", "backend services must authenticate with private_key_jwt"
            )
        endpoint = self._audience(form, client)
        requested = (form.get("scope") or "").strip()
        if not requested:
            raise TokenEndpointError("invalid_scope", "scope is required")
        scopes = self._scopes(requested, client, endpoint)
        issued = await self._tokens.issue_for_client(
            client, aud=endpoint.base_url, scopes=scopes, syntax=scopes.requested_syntax
        )
        await dispatch(
            self._events,
            AuthorizationEvent(
                AuthorizationEventType.TOKEN_ISSUED,
                client.client_id,
                self._clock.now(),
                details={
                    "grant_type": GrantType.CLIENT_CREDENTIALS.value,
                    "aud": endpoint.base_url,
                },
            ),
        )
        return issued

    def _audience(self, form: Mapping[str, str], client: Client) -> FhirEndpointSettings:
        """Choose the one FHIR server the token is for (FR-004a, RFC 8707 §2)."""
        named = [form[name] for name in ("resource", "aud") if form.get(name)]
        candidates = [
            e
            for e in self._settings.endpoints
            if Capability.CLIENT_CONFIDENTIAL_ASYMMETRIC in self._settings.effective_capabilities(e)
            and (not client.allowed_audiences or e.base_url in client.allowed_audiences)
        ]
        if not named:
            if len(candidates) != 1:
                raise TokenEndpointError(
                    "invalid_request",
                    "resource is required when the client may access several FHIR servers",
                )
            return candidates[0]
        normalised = {normalize_base_url(value) for value in named}
        if len(normalised) != 1:
            raise TokenEndpointError("invalid_request", "resource and aud must be the same")
        [wanted] = normalised
        parts = urlsplit(wanted)
        chosen = next((e for e in candidates if e.base_url == wanted), None)
        if not (parts.scheme and parts.netloc) or chosen is None:
            raise TokenEndpointError(
                "invalid_target", "the client may not obtain access for this resource"
            )
        return chosen

    def _scopes(self, requested: str, client: Client, endpoint: FhirEndpointSettings) -> ScopeSet:
        """Negotiate the scopes (FR-003) and apply the backend filter (FR-004)."""
        strict = self._policy is NegotiationPolicy.STRICT
        try:
            result = negotiate(
                requested,
                allowed=client.allowed_scopes,
                supported=endpoint.scopes_supported,
                options=NegotiationOptions(policy=self._policy, fhir_version=endpoint.fhir_version),
            )
        except InvalidScopeError:
            raise TokenEndpointError("invalid_scope", "a requested scope is invalid") from None
        if strict and result.dropped:
            raise TokenEndpointError(
                "invalid_scope", "the requested scopes cannot be granted as requested"
            )
        granted, removed = backend_scopes(
            result.granted,
            allow_non_system=self._settings.allow_non_system_scopes_for_backend,
        )
        if strict and removed:
            raise TokenEndpointError(
                "invalid_scope", "launch, identity and refresh scopes are not for backend services"
            )
        if not len(granted):
            raise TokenEndpointError("invalid_scope", "none of the requested scopes can be granted")
        return granted
