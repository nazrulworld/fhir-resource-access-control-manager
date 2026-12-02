"""SMART capabilities (SMART App Launch v2.2.0, conformance.html#capabilities)."""

from __future__ import annotations

from enum import StrEnum
from typing import Final
from urllib.parse import urlsplit

__all__ = [
    "CLIENT_CAPABILITIES",
    "EXPERIMENTAL_CAPABILITIES",
    "LAUNCH_CAPABILITIES",
    "Capability",
    "is_absolute_uri",
    "parse_capability",
]


class Capability(StrEnum):
    """The capability strings that SMART reserves.

    Capabilities defined by other parties must be full URIs.
    """

    LAUNCH_EHR = "launch-ehr"
    """Supports the EHR launch."""
    LAUNCH_STANDALONE = "launch-standalone"
    """Supports the standalone launch."""
    AUTHORIZE_POST = "authorize-post"
    """Supports POST-based authorization requests."""
    CLIENT_PUBLIC = "client-public"
    """Supports public clients (no client authentication)."""
    CLIENT_CONFIDENTIAL_SYMMETRIC = "client-confidential-symmetric"
    """Supports confidential clients authenticating with a shared secret."""
    CLIENT_CONFIDENTIAL_ASYMMETRIC = "client-confidential-asymmetric"
    """Supports confidential clients authenticating with a private key JWT."""
    SSO_OPENID_CONNECT = "sso-openid-connect"
    """Supports SMART's OpenID Connect profile."""
    CONTEXT_BANNER = "context-banner"
    """Supports the ``need_patient_banner`` launch context."""
    CONTEXT_STYLE = "context-style"
    """Supports the ``smart_style_url`` launch context (experimental)."""
    CONTEXT_EHR_PATIENT = "context-ehr-patient"
    """Supports patient context at EHR launch."""
    CONTEXT_EHR_ENCOUNTER = "context-ehr-encounter"
    """Supports encounter context at EHR launch."""
    CONTEXT_STANDALONE_PATIENT = "context-standalone-patient"
    """Supports patient context at standalone launch."""
    CONTEXT_STANDALONE_ENCOUNTER = "context-standalone-encounter"
    """Supports encounter context at standalone launch."""
    PERMISSION_OFFLINE = "permission-offline"
    """Supports ``offline_access`` refresh tokens."""
    PERMISSION_ONLINE = "permission-online"
    """Supports ``online_access`` refresh tokens (experimental)."""
    PERMISSION_PATIENT = "permission-patient"
    """Supports patient-level scopes."""
    PERMISSION_USER = "permission-user"
    """Supports user-level scopes."""
    PERMISSION_V1 = "permission-v1"
    """Supports SMART v1 scope syntax."""
    PERMISSION_V2 = "permission-v2"
    """Supports SMART v2 scope syntax."""
    SMART_APP_STATE = "smart-app-state"
    """Supports SMART App State (experimental)."""


CLIENT_CAPABILITIES: Final = frozenset(
    {
        Capability.CLIENT_PUBLIC,
        Capability.CLIENT_CONFIDENTIAL_SYMMETRIC,
        Capability.CLIENT_CONFIDENTIAL_ASYMMETRIC,
    }
)
"""Capabilities that enable a client type."""

LAUNCH_CAPABILITIES: Final = frozenset({Capability.LAUNCH_EHR, Capability.LAUNCH_STANDALONE})
"""Capabilities that need an authorization endpoint."""

EXPERIMENTAL_CAPABILITIES: Final = frozenset(
    {Capability.CONTEXT_STYLE, Capability.PERMISSION_ONLINE, Capability.SMART_APP_STATE}
)
"""Capabilities the IG marks experimental."""

_BY_VALUE: Final = {c.value: c for c in Capability}


def is_absolute_uri(value: str) -> bool:
    """Return True for an absolute URI with a scheme and an authority or a ``urn:`` path."""
    parts = urlsplit(value)
    if not parts.scheme:
        return False
    if parts.scheme.lower() == "urn":
        return bool(parts.path)
    return bool(parts.netloc)


def parse_capability(value: str) -> Capability | str:
    """Return the :class:`Capability` for a reserved string, or the URI for an extension.

    Raises:
        ValueError: If ``value`` is neither a SMART capability nor an absolute URI.
    """
    if value in _BY_VALUE:
        return _BY_VALUE[value]
    if is_absolute_uri(value):
        return value
    msg = f"unknown capability {value!r}: non-SMART capabilities must be absolute URIs"
    raise ValueError(msg)
