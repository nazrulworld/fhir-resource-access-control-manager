"""Grant handlers of the token endpoint (RFC 6749 §4.1.3; app-launch.html#obtain-access-token)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from fracm.authz.errors import TokenEndpointError
from fracm.oauth import GrantType
from fracm.tokens.refresh import RefreshError

if TYPE_CHECKING:
    from collections.abc import Mapping

    from fracm.authz.service import AuthorizationService
    from fracm.clients.model import Client
    from fracm.token_endpoint.client_credentials import ClientCredentialsGrant
    from fracm.tokens import IssuedTokens, TokenService

__all__ = ["GrantHandler"]


def _required(form: Mapping[str, str], name: str) -> str:
    value = form.get(name)
    if not value:
        raise TokenEndpointError("invalid_request", f"{name} is required")
    return value


class GrantHandler:
    """Dispatches token requests by ``grant_type``.

    Args:
        authz: Redeems authorization codes.
        tokens: Issues and refreshes tokens.
        client_credentials: The backend-services grant. Without it, ``client_credentials``
            requests get ``unsupported_grant_type``.
    """

    def __init__(
        self,
        *,
        authz: AuthorizationService,
        tokens: TokenService,
        client_credentials: ClientCredentialsGrant | None = None,
    ) -> None:
        self._authz = authz
        self._tokens = tokens
        self._client_credentials = client_credentials

    async def handle(self, form: Mapping[str, str], client: Client) -> IssuedTokens:
        """Run the grant and return the issued tokens."""
        grant_type = _required(form, "grant_type")
        if grant_type == GrantType.AUTHORIZATION_CODE:
            return await self._authorization_code(form, client)
        if grant_type == GrantType.REFRESH_TOKEN:
            return await self._refresh_token(form, client)
        if grant_type == GrantType.CLIENT_CREDENTIALS and self._client_credentials is not None:
            return await self._client_credentials.handle(form, client)
        raise TokenEndpointError(
            "unsupported_grant_type", f"grant_type {grant_type!r} is not supported"
        )

    async def _authorization_code(self, form: Mapping[str, str], client: Client) -> IssuedTokens:
        if GrantType.AUTHORIZATION_CODE not in client.grant_types:
            raise TokenEndpointError(
                "unauthorized_client", "the client may not use the authorization code grant"
            )
        code = _required(form, "code")
        verifier = _required(form, "code_verifier")
        redirect_uri = form.get("redirect_uri")
        if redirect_uri is None:
            if len(client.redirect_uris) != 1:
                raise TokenEndpointError("invalid_request", "redirect_uri is required")
            redirect_uri = client.redirect_uris[0]
        redeemed = await self._authz.redeem_code(
            code, client=client, redirect_uri=redirect_uri, code_verifier=verifier
        )
        return await self._tokens.issue_for_code(redeemed, client=client)

    async def _refresh_token(self, form: Mapping[str, str], client: Client) -> IssuedTokens:
        # SMART apps register the authorization code grant and receive refresh tokens with it,
        # so either grant type permits refreshing.
        if not client.grant_types & {GrantType.REFRESH_TOKEN, GrantType.AUTHORIZATION_CODE}:
            raise TokenEndpointError(
                "unauthorized_client", "the client may not use the refresh token grant"
            )
        token = _required(form, "refresh_token")
        try:
            return await self._tokens.refresh(token, client=client, scope=form.get("scope"))
        except RefreshError as error:
            raise TokenEndpointError(error.error, error.description) from None
