"""Parsing and validating authorization requests (research R10 steps 1 to 4).

The order matters: until the client and its redirect URI are trusted, errors are shown on an
error page; after that they are redirected to the client with ``state`` and ``iss`` (RFC 9207).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING, Any, Final, cast

from fracm.authz.errors import AuthorizationError
from fracm.authz.pkce import S256, is_valid_challenge
from fracm.clients.errors import ClientUnavailable
from fracm.config import normalize_base_url
from fracm.oauth import GrantType

if TYPE_CHECKING:
    from collections.abc import Sequence

    from pydantic import JsonValue

    from fracm.clients.model import Client
    from fracm.clients.service import ClientService
    from fracm.config import AuthorizationServerSettings

__all__ = [
    "MAX_BODY_BYTES",
    "PROMPTS",
    "AuthorizationRequest",
    "parse_authorization_request",
]

MAX_BODY_BYTES: Final = 32 * 1024
MAX_NONCE: Final = 256
MAX_PARAM: Final = 2048
PROMPTS: Final = frozenset({"none", "login", "consent", "select_account"})


@dataclass(frozen=True, slots=True)
class AuthorizationRequest:
    """A validated authorization request (data-model §2)."""

    client_id: str
    redirect_uri: str
    state: str
    aud: str
    scope: str
    code_challenge: str
    nonce: str | None = None
    prompt: frozenset[str] = frozenset()
    max_age: int | None = None
    login_hint: str | None = None
    launch: str | None = None
    ui_locales: str | None = None

    def to_json(self) -> dict[str, JsonValue]:
        """Return the stored form (for the transaction)."""
        data: dict[str, object] = asdict(self)
        data["prompt"] = sorted(self.prompt)
        return cast("dict[str, JsonValue]", data)

    @classmethod
    def from_json(cls, data: dict[str, JsonValue]) -> AuthorizationRequest:
        """Read the stored form."""
        values: dict[str, Any] = dict(data)
        values["prompt"] = frozenset(cast("list[str]", values.get("prompt") or []))
        return cls(**values)


def _page(error: str, description: str, *, status: int = 400) -> AuthorizationError:
    return AuthorizationError(error, description, redirectable=False, status=status)


def _single(params: Sequence[tuple[str, str]]) -> dict[str, str]:
    values: dict[str, str] = {}
    for name, value in params:
        if name in values:
            msg = f"parameter {name!r} must not be repeated"
            raise _page("invalid_request", msg)
        if len(value) > MAX_PARAM and name != "scope":
            msg = f"parameter {name!r} is too long"
            raise _page("invalid_request", msg)
        values[name] = value
    return values


async def _client(values: dict[str, str], clients: ClientService) -> Client:
    client_id = values.get("client_id")
    if not client_id:
        raise _page("invalid_request", "client_id is required")
    try:
        return await clients.get_active(client_id)
    except ClientUnavailable:
        raise _page("invalid_request", "the client is unknown or not active") from None


def _redirect_uri(values: dict[str, str], client: Client) -> str:
    requested = values.get("redirect_uri")
    if requested is None:
        if len(client.redirect_uris) == 1:
            return client.redirect_uris[0]
        raise _page("invalid_request", "redirect_uri is required")
    if requested not in client.redirect_uris:
        raise _page("invalid_request", "redirect_uri is not registered for this client")
    return requested


@dataclass(frozen=True, slots=True)
class _Fail:
    redirect_uri: str
    state: str | None

    def __call__(self, error: str, description: str) -> AuthorizationError:
        return AuthorizationError(
            error, description, redirectable=True, redirect_uri=self.redirect_uri, state=self.state
        )


def _check_response(
    values: dict[str, str], settings: AuthorizationServerSettings, client: Client, fail: _Fail
) -> str:
    response_type = values.get("response_type")
    if response_type is None:
        raise fail("invalid_request", "response_type is required")
    if response_type not in settings.response_types_supported:
        raise fail("unsupported_response_type", "only response_type=code is supported")
    if values.get("response_mode", "query") != "query":
        raise fail("invalid_request", "only response_mode=query is supported")
    if GrantType.AUTHORIZATION_CODE not in client.grant_types:
        raise fail("unauthorized_client", "the client may not use the authorization code grant")
    if not fail.state:
        raise fail("invalid_request", "state is required")
    return fail.state


def _check_pkce(values: dict[str, str], fail: _Fail) -> str:
    challenge = values.get("code_challenge")
    method = values.get("code_challenge_method")
    if not challenge or not method:
        raise fail("invalid_request", "code_challenge and code_challenge_method are required")
    if method != S256:
        raise fail("invalid_request", "code_challenge_method must be S256")
    if not is_valid_challenge(challenge):
        raise fail("invalid_request", "code_challenge must be 43 base64url characters")
    return challenge


def _check_aud(
    values: dict[str, str], settings: AuthorizationServerSettings, client: Client, fail: _Fail
) -> str:
    aud = values.get("aud")
    resource = values.get("resource")
    if aud and resource and normalize_base_url(aud) != normalize_base_url(resource):
        raise fail("invalid_request", "aud and resource must name the same FHIR server")
    target = aud or resource
    if not target:
        raise fail("invalid_request", "aud is required")
    endpoint = settings.endpoint_for(target)
    if endpoint is None:
        raise fail("invalid_request", "aud is not a FHIR server of this authorization server")
    if client.allowed_audiences and endpoint.base_url not in client.allowed_audiences:
        raise fail("invalid_request", "the client may not access this FHIR server")
    return endpoint.base_url


def _check_scope(values: dict[str, str], fail: _Fail) -> tuple[str, str | None]:
    scope = values.get("scope", "").strip()
    if not scope:
        raise fail("invalid_request", "scope is required")
    launch = values.get("launch")
    wants_launch = "launch" in scope.split()
    if launch and not wants_launch:
        raise fail("invalid_request", "a launch parameter requires the launch scope")
    if wants_launch and not launch:
        raise fail("invalid_request", "the launch scope requires a launch parameter")
    return scope, launch


def _check_oidc(values: dict[str, str], fail: _Fail) -> tuple[frozenset[str], int | None]:
    nonce = values.get("nonce")
    if nonce is not None and len(nonce) > MAX_NONCE:
        raise fail("invalid_request", "nonce is too long")
    prompt = frozenset(values.get("prompt", "").split())
    if prompt == frozenset({"none", "select_account"}):
        raise fail("account_selection_required", "an account must be selected interactively")
    if not prompt <= PROMPTS or ("none" in prompt and len(prompt) > 1):
        raise fail("invalid_request", "prompt is not valid")
    max_age = values.get("max_age")
    if max_age is not None and not (max_age.isascii() and max_age.isdigit()):
        raise fail("invalid_request", "max_age must be a non-negative integer")
    return prompt, None if max_age is None else int(max_age)


async def parse_authorization_request(
    params: Sequence[tuple[str, str]],
    *,
    settings: AuthorizationServerSettings,
    clients: ClientService,
    body_size: int = 0,
) -> tuple[AuthorizationRequest, Client]:
    """Validate the parameters of a GET query or POST form.

    Args:
        params: The parameters in order, including repeats.
        settings: The server settings.
        clients: The client registry.
        body_size: The size of a POST body in bytes.

    Returns:
        The validated request and its client.

    Raises:
        AuthorizationError: For any invalid request. ``redirectable`` tells the caller whether
            to redirect to the client or show an error page.
    """
    if body_size > MAX_BODY_BYTES:
        raise _page("invalid_request", "the request is too large", status=413)
    values = _single(params)
    client = await _client(values, clients)
    fail = _Fail(_redirect_uri(values, client), values.get("state"))
    state = _check_response(values, settings, client, fail)
    challenge = _check_pkce(values, fail)
    aud = _check_aud(values, settings, client, fail)
    scope, launch = _check_scope(values, fail)
    prompt, max_age = _check_oidc(values, fail)
    request = AuthorizationRequest(
        client_id=client.client_id,
        redirect_uri=fail.redirect_uri,
        state=state,
        aud=aud,
        scope=scope,
        code_challenge=challenge,
        nonce=values.get("nonce"),
        prompt=prompt,
        max_age=max_age,
        login_hint=values.get("login_hint"),
        launch=launch,
        ui_locales=values.get("ui_locales"),
    )
    return request, client
