"""Private grammar constants for SMART scopes.

The grammar is documented in ``specs/001-smart-scope-parser/contracts/scope-grammar.md``.
"""

from __future__ import annotations

import re
from typing import Final
from urllib.parse import urlsplit

NQCHAR_TOKEN: Final = re.compile(r"[\x21\x23-\x5B\x5D-\x7E]+")
"""RFC 6749 §3.3 ``scope-token``: printable ASCII except space, ``"`` and ``\\``."""

RESOURCE_SHAPE: Final = re.compile(
    r"(?P<ctx>[A-Za-z]+)/(?P<type>[^.?]*)\.(?P<perm>[^?]*)(?:\?(?P<query>.*))?",
    re.DOTALL,
)
"""Permissive shape of a resource scope. Each part is validated separately so that errors are
specific."""

RESOURCE_TYPE_SHAPE: Final = re.compile(r"\*|[A-Z][A-Za-z]*")
"""Always enforced, even when resource-type validation is disabled."""

V1_SUFFIXES: Final = frozenset({"read", "write", "*"})

LAUNCH: Final = re.compile(r"launch(?:/(?P<type>[^?]+)(?:\?(?P<query>.*))?)?", re.DOTALL)
LAUNCH_TYPE: Final = re.compile(r"[a-z][a-z0-9]*")
LAUNCH_TYPE_ANY_CASE: Final = re.compile(r"[A-Za-z][A-Za-z0-9]*")

PARAM_NAME: Final = re.compile(r"[A-Za-z0-9_.:-]+")
BAD_PERCENT: Final = re.compile(r"%(?![0-9A-Fa-f]{2})")

SMART_URI_PREFIX: Final = "http://smarthealthit.org/fhir/scopes/"
OIDC_URI_PREFIX: Final = "http://openid.net/specs/openid-connect-core-1_0#"

IG_DEFINED_ROLES: Final[frozenset[str]] = frozenset()
"""Relative role names that SMART App Launch defines.

v2.2.0 defines none. Every role must therefore be an absolute URI.
"""

_SCHEME: Final = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*")


def is_absolute_uri(text: str) -> bool:
    """Return True for ``scheme://authority...`` URIs and for ``urn:`` URIs."""
    parts = urlsplit(text)
    if not parts.scheme or not _SCHEME.fullmatch(parts.scheme):
        return False
    if parts.scheme.lower() == "urn":
        return bool(parts.path)
    return bool(parts.netloc)
