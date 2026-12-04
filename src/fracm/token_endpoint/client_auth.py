"""Client authentication at the token endpoint (RFC 6749 §2.3, research R11).

Exactly one method per request, and it must be the client's registered
``token_endpoint_auth_method``.
"""

from __future__ import annotations

import base64
import binascii
from enum import StrEnum
from typing import TYPE_CHECKING, Final, Protocol
from urllib.parse import unquote_plus

from fracm.authz.errors import InvalidClient, TokenEndpointError
from fracm.clients.errors import ClientUnavailable
from fracm.oauth import TokenEndpointAuthMethod

if TYPE_CHECKING:
    from collections.abc import Mapping

    from fracm.clients.model import Client
    from fracm.clients.service import ClientService

__all__ = ["JWT_BEARER", "AssertionVerifier", "ClientAuthenticator", "PresentedMethod"]

JWT_BEARER: Final = "urn:ietf:params:oauth:client-assertion-type:jwt-bearer"
"""The ``client_assertion_type`` of ``private_key_jwt`` client authentication (RFC 7523)."""


class PresentedMethod(StrEnum):
    """How the client tried to authenticate."""

    NONE = "none"
    BASIC = "client_secret_basic"
    POST = "client_secret_post"
    JWT = "private_key_jwt"


class AssertionVerifier(Protocol):
    """Verifies ``private_key_jwt`` assertions and returns the authenticated client."""

    async def verify(self, assertion: str, *, assertion_type: str | None) -> Client:
        """Raise :class:`InvalidClient` unless the assertion is valid."""
        ...


def _basic(authorization: str) -> tuple[str, str]:
    """Decode ``Basic`` credentials; each part is form-encoded (RFC 6749 §2.3.1)."""
    try:
        decoded = base64.b64decode(authorization[6:].strip(), validate=True).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError):
        raise InvalidClient("malformed Basic credentials", basic=True) from None
    client_id, sep, secret = decoded.partition(":")
    if not sep or not client_id:
        raise InvalidClient("malformed Basic credentials", basic=True)
    return unquote_plus(client_id), unquote_plus(secret)


class ClientAuthenticator:
    """Authenticates the client of a token request.

    Args:
        clients: The client registry.
        assertions: The ``private_key_jwt`` verifier. Without one, assertions are rejected.
    """

    def __init__(
        self, *, clients: ClientService, assertions: AssertionVerifier | None = None
    ) -> None:
        self._clients = clients
        self._assertions = assertions

    async def authenticate(
        self, form: Mapping[str, str], authorization: str | None = None
    ) -> Client:
        """Return the authenticated, active client.

        Raises:
            TokenEndpointError: ``invalid_request`` when several methods are combined.
            InvalidClient: When authentication fails.
        """
        basic = authorization is not None and authorization[:6].lower() == "basic "
        presented = [
            method
            for method, used in (
                (PresentedMethod.BASIC, basic),
                (PresentedMethod.POST, "client_secret" in form),
                (
                    PresentedMethod.JWT,
                    "client_assertion" in form or "client_assertion_type" in form,
                ),
            )
            if used
        ]
        if len(presented) > 1:
            msg = "use exactly one client authentication method"
            raise TokenEndpointError("invalid_request", msg)
        method = presented[0] if presented else PresentedMethod.NONE
        secret: str | None
        if method is PresentedMethod.JWT:
            return await self._jwt(form)
        if method is PresentedMethod.BASIC:
            assert authorization is not None  # noqa: S101
            client_id, secret = _basic(authorization)
            if form.get("client_id", client_id) != client_id:
                raise TokenEndpointError("invalid_request", "client_id does not match")
        else:
            client_id, secret = form.get("client_id", ""), form.get("client_secret")
        if not client_id:
            raise InvalidClient("client_id is required")
        client = await self._client(client_id, basic=basic)
        if client.token_endpoint_auth_method.value != method.value:
            raise InvalidClient(
                "the client must use its registered authentication method", basic=basic
            )
        if secret is not None and not await self._clients.verify_secret(client_id, secret):
            raise InvalidClient(basic=basic)
        return client

    async def _client(self, client_id: str, *, basic: bool) -> Client:
        try:
            return await self._clients.get_active(client_id)
        except ClientUnavailable:
            raise InvalidClient(basic=basic) from None

    async def _jwt(self, form: Mapping[str, str]) -> Client:
        assertion = form.get("client_assertion")
        if self._assertions is None or not assertion:
            raise InvalidClient("private_key_jwt is not available")
        client = await self._assertions.verify(
            assertion, assertion_type=form.get("client_assertion_type")
        )
        if form.get("client_id", client.client_id) != client.client_id:
            raise TokenEndpointError("invalid_request", "client_id does not match")
        if client.token_endpoint_auth_method is not TokenEndpointAuthMethod.PRIVATE_KEY_JWT:
            raise InvalidClient("the client must use its registered authentication method")
        return client
