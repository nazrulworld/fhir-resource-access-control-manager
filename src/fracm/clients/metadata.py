"""Conversion between RFC 7591 client metadata and :class:`ClientDraft` / :class:`Client`.

The mapping is defined in contracts/client-metadata.md. Unknown metadata fields are kept and
echoed back (RFC 7591 §2). Server-managed fields, and anything that could carry a secret, are
rejected on input.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Final, TypeVar, cast

from fracm.clients.model import ClientDraft, ClientStatus
from fracm.clients.validation import (
    ClientValidationCode,
    ClientValidationError,
    ClientValidationIssue,
)
from fracm.oauth import ClientType, GrantType, TokenEndpointAuthMethod
from fracm.scopes import render_scopes

if TYPE_CHECKING:
    from pydantic import JsonValue

    from fracm.appstate.model import StateCodeTrust
    from fracm.clients.model import Client

__all__ = [
    "ADMIN_ONLY_FIELDS",
    "SERVER_MANAGED_FIELDS",
    "client_to_metadata",
    "draft_from_metadata",
]

PRE_AUTHORIZED: Final = "fracm_pre_authorized"
APP_STATE_TRUST: Final = "fracm_app_state_trust"
ADMIN_ONLY_FIELDS: Final = frozenset({PRE_AUTHORIZED, APP_STATE_TRUST})
"""Fields only an administrator may set; rejected in dynamic registration."""

SERVER_MANAGED_FIELDS: Final = frozenset(
    {
        "client_secret",
        "client_secret_expires_at",
        "client_id_issued_at",
        "registration_access_token",
        "registration_client_uri",
        "created_at",
        "updated_at",
        "version",
        "origin",
    }
)
"""Fields a caller may never set. They are produced by the server."""

_STRING_FIELDS: Final = (
    "launch_uri",
    "scope",
    "jwks_uri",
    "token_endpoint_auth_signing_alg",
    "client_name",
    "client_id",
)
_LIST_FIELDS: Final = ("grant_types", "redirect_uris", "fhir_audiences", "response_types")
_MAPPED: Final = frozenset(
    {
        *_STRING_FIELDS,
        *_LIST_FIELDS,
        "client_type",
        "token_endpoint_auth_method",
        "jwks",
        "status",
        "software_statement",
        PRE_AUTHORIZED,
        APP_STATE_TRUST,
    }
)
_TYPE_FOR_METHOD: Final = {
    TokenEndpointAuthMethod.NONE: ClientType.PUBLIC,
    TokenEndpointAuthMethod.CLIENT_SECRET_BASIC: ClientType.CONFIDENTIAL_SYMMETRIC,
    TokenEndpointAuthMethod.CLIENT_SECRET_POST: ClientType.CONFIDENTIAL_SYMMETRIC,
    TokenEndpointAuthMethod.PRIVATE_KEY_JWT: ClientType.CONFIDENTIAL_ASYMMETRIC,
}


def _issue(field: str, message: str) -> ClientValidationIssue:
    return ClientValidationIssue(field, ClientValidationCode.INVALID_FIELD, message)


def _strings(data: Mapping[str, object], issues: list[ClientValidationIssue]) -> dict[str, str]:
    out: dict[str, str] = {}
    for name in _STRING_FIELDS:
        value = data.get(name)
        if value is None:
            continue
        if isinstance(value, str):
            out[name] = value
        else:
            issues.append(_issue(name, f"{name} must be a string"))
    return out


def _lists(
    data: Mapping[str, object], issues: list[ClientValidationIssue]
) -> dict[str, tuple[str, ...]]:
    out: dict[str, tuple[str, ...]] = {}
    for name in _LIST_FIELDS:
        value = data.get(name)
        if value is None:
            continue
        items = cast("list[object]", value) if isinstance(value, list) else None
        if items is None or not all(isinstance(i, str) for i in items):
            issues.append(_issue(name, f"{name} must be an array of strings"))
            continue
        out[name] = tuple(cast("list[str]", items))
    return out


E = TypeVar("E", ClientType, TokenEndpointAuthMethod, ClientStatus)


def _enum_field(
    data: Mapping[str, object], name: str, enum: type[E], issues: list[ClientValidationIssue]
) -> E | None:
    value = data.get(name)
    if value is None:
        return None
    try:
        if not isinstance(value, str):
            raise ValueError(value)
        return enum(value)
    except ValueError:
        issues.append(_issue(name, f"unsupported {name} {value!r}"))
        return None


def draft_from_metadata(
    data: Mapping[str, JsonValue], *, client_type: ClientType | None = None, admin: bool = False
) -> ClientDraft:
    """Build a :class:`ClientDraft` from RFC 7591 metadata (plus fracm's admin fields).

    Args:
        data: The decoded JSON object.
        client_type: Force a client type. Otherwise it comes from ``client_type`` or is
            derived from ``token_endpoint_auth_method``: ``none`` means public, the
            ``client_secret_*`` methods mean symmetric, and ``private_key_jwt`` means
            asymmetric. Without either, a client that sends keys is asymmetric and any other
            client is public.
        admin: Accept administrator-only fields such as ``fracm_pre_authorized`` and
            ``fracm_app_state_trust``. Otherwise they are rejected.

    Raises:
        ClientValidationError: When a field has the wrong JSON type or a server-managed field
            is present. Semantic validation happens later, in
            :func:`~fracm.clients.validation.validate_client`.
    """
    raw = cast("Mapping[str, object]", data)
    issues = [
        _issue(name, f"{name} is set by the server")
        for name in sorted(SERVER_MANAGED_FIELDS & set(raw))
    ]
    strings = _strings(raw, issues)
    lists = _lists(raw, issues)
    method = _enum_field(raw, "token_endpoint_auth_method", TokenEndpointAuthMethod, issues)
    declared_type = _enum_field(raw, "client_type", ClientType, issues)
    status = _enum_field(raw, "status", ClientStatus, issues)
    jwks = raw.get("jwks")
    if jwks is not None and not isinstance(jwks, Mapping):
        issues.append(_issue("jwks", "jwks must be a JSON object"))
        jwks = None
    pre_authorized = raw.get(PRE_AUTHORIZED, False)
    if not admin:
        issues.extend(
            _issue(name, f"{name} can only be set by an administrator")
            for name in sorted(ADMIN_ONLY_FIELDS & set(raw))
        )
    elif not isinstance(pre_authorized, bool):
        issues.append(_issue(PRE_AUTHORIZED, f"{PRE_AUTHORIZED} must be a boolean"))
    trust = _app_state_trust(raw.get(APP_STATE_TRUST, []), issues) if admin else ()
    if lists.get("response_types", ("code",)) != ("code",):
        issues.append(_issue("response_types", "only ['code'] is supported"))
    if issues:
        raise ClientValidationError(tuple(issues))

    resolved = client_type or declared_type
    if resolved is None and method is not None:
        resolved = _TYPE_FOR_METHOD[method]
    if resolved is None:
        has_keys = jwks is not None or "jwks_uri" in strings
        resolved = ClientType.CONFIDENTIAL_ASYMMETRIC if has_keys else ClientType.PUBLIC
    extras = {k: v for k, v in data.items() if k not in _MAPPED}
    return ClientDraft(
        client_type=resolved,
        token_endpoint_auth_method=method,
        grant_types=lists.get("grant_types", (GrantType.AUTHORIZATION_CODE,)),
        redirect_uris=lists.get("redirect_uris", ()),
        launch_uri=strings.get("launch_uri"),
        scope=strings.get("scope", ""),
        allowed_audiences=lists.get("fhir_audiences", ()),
        jwks_uri=strings.get("jwks_uri"),
        jwks=cast("Mapping[str, JsonValue] | None", jwks),
        token_endpoint_auth_signing_alg=strings.get("token_endpoint_auth_signing_alg"),
        client_name=strings.get("client_name"),
        metadata=extras,
        client_id=strings.get("client_id"),
        status=status or ClientStatus.ACTIVE,
        pre_authorized=pre_authorized is True,
        app_state_trust=trust,
    )


def _app_state_trust(
    value: object, issues: list[ClientValidationIssue]
) -> tuple[StateCodeTrust, ...]:
    """Parse ``fracm_app_state_trust`` (experimental, feature 006 data-model.md §3)."""
    from fracm.appstate.model import StateCodeTrust  # noqa: PLC0415 - avoids an import cycle

    if not isinstance(value, list):
        issues.append(_issue(APP_STATE_TRUST, f"{APP_STATE_TRUST} must be a list"))
        return ()
    entries: list[StateCodeTrust] = []
    for item in cast("list[object]", value):
        try:
            if not isinstance(item, Mapping):
                msg = "each entry must be a JSON object"
                raise ValueError(msg)
            entries.append(StateCodeTrust.from_json(cast("Mapping[str, JsonValue]", item)))
        except ValueError as exc:
            issues.append(_issue(APP_STATE_TRUST, f"{APP_STATE_TRUST}: {exc}"))
    return tuple(entries)


def client_to_metadata(client: Client, *, admin: bool = False) -> dict[str, JsonValue]:
    """Return the client as RFC 7591 metadata.

    Args:
        client: The client.
        admin: Also include fracm's administrative fields (``client_type``, ``status``,
            ``origin``, timestamps, ``version`` and ``fracm_pre_authorized``).

    Returns:
        A JSON object. It never contains secrets or verifiers.
    """
    out: dict[str, object] = {
        "client_id": client.client_id,
        "token_endpoint_auth_method": str(client.token_endpoint_auth_method),
        "grant_types": sorted(str(g) for g in client.grant_types),
        "scope": render_scopes(client.allowed_scopes),
    }
    if GrantType.AUTHORIZATION_CODE in client.grant_types:
        out["response_types"] = ["code"]
    if client.redirect_uris:
        out["redirect_uris"] = list(client.redirect_uris)
    optional: dict[str, object] = {
        "launch_uri": client.launch_uri,
        "jwks_uri": client.jwks_uri,
        "jwks": dict(client.jwks) if client.jwks is not None else None,
        "token_endpoint_auth_signing_alg": client.token_endpoint_auth_signing_alg,
        "client_name": client.client_name,
        "fhir_audiences": sorted(client.allowed_audiences) or None,
    }
    out.update({k: v for k, v in optional.items() if v is not None})
    out.update(client.metadata)
    if admin:
        out.update(
            {
                "client_type": str(client.client_type),
                "status": str(client.status),
                "origin": str(client.origin),
                "created_at": client.created_at.isoformat(),
                "updated_at": client.updated_at.isoformat(),
                "version": client.version,
                PRE_AUTHORIZED: client.pre_authorized,
                APP_STATE_TRUST: [t.to_json() for t in client.app_state_trust],
            }
        )
        if client.secret_expires_at is not None:
            out["client_secret_expires_at"] = int(client.secret_expires_at.timestamp())
    return cast("dict[str, JsonValue]", out)
