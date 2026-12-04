"""App State value types, **experimental** (SMART App Launch v2.2.0 app-state.html).

Pure data: no web framework, no database (feature 006 data-model.md §1-§3).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Final
from urllib.parse import urlsplit

from fracm.config.capabilities import is_absolute_uri

if TYPE_CHECKING:
    from collections.abc import Mapping
    from datetime import datetime

    from pydantic import JsonValue

__all__ = [
    "AppStateRecord",
    "StateCode",
    "StateCodeTrust",
    "TrustContext",
    "origin_of",
]

FHIR_ID: Final = re.compile(r"[A-Za-z0-9\-.]{1,64}")
"""The FHIR ``id`` datatype."""

_DEFAULT_PORTS: Final = {"http": 80, "https": 443}


def origin_of(uri: str) -> str | None:
    """Return the origin ``scheme://host[:port]`` of an absolute http(s) URL, else None.

    The scheme and host are lower-cased and default ports dropped, so equal origins compare
    equal (experimental; feature 006 data-model.md §3).
    """
    try:
        parts = urlsplit(uri)
        port = parts.port
    except ValueError:
        return None
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    if scheme not in _DEFAULT_PORTS or not host or parts.username or parts.password:
        return None
    if ":" in host:  # IPv6 literal: keep the brackets of RFC 3986 §3.2.2
        host = f"[{host}]"
    if port is None or port == _DEFAULT_PORTS[scheme]:
        return f"{scheme}://{host}"
    return f"{scheme}://{host}:{port}"


@dataclass(frozen=True, slots=True)
class StateCode:
    """A state code ``system|code`` chosen by the app, **experimental** (app-state.html).

    Attributes:
        system: An absolute URI without ``|``.
        code: A non-empty code without ``|``.
    """

    system: str
    code: str

    def __post_init__(self) -> None:
        """Validate the parts (data-model.md §1)."""
        if not self.system or "|" in self.system or not is_absolute_uri(self.system):
            msg = "a state code system must be an absolute URI without '|'"
            raise ValueError(msg)
        if not self.code or "|" in self.code:
            msg = "a state code must be non-empty and without '|'"
            raise ValueError(msg)

    @classmethod
    def parse(cls, value: str) -> StateCode:
        """Parse ``system|code``.

        Raises:
            ValueError: When ``value`` is not exactly one ``system|code`` pair.
        """
        system, bar, code = value.partition("|")
        if not bar:
            msg = "a state code has the form system|code"
            raise ValueError(msg)
        return cls(system, code)

    def __str__(self) -> str:
        """Return ``system|code``."""
        return f"{self.system}|{self.code}"


class TrustContext(StrEnum):
    """The context of App State access, **experimental** (app-state.html, access control)."""

    PATIENT = "patient"
    """State whose subject is the patient in context."""
    USER = "user"
    """State whose subject is the app's user (``fhirUser``)."""
    GLOBAL = "global"
    """State without a subject (administrative apps)."""


@dataclass(frozen=True, slots=True)
class StateCodeTrust:
    """Which state codes an app may reach, **experimental** (data-model.md §3, FR-012).

    Exactly one of ``system`` (an exact system) and ``system_origin`` (every system with that
    origin) is set.

    Attributes:
        system: An exact code system.
        system_origin: An origin ``scheme://host[:port]``; matches every system with exactly
            that origin.
        code: One code, or None for every code of the matched systems.
        contexts: The contexts the trust applies to (non-empty).
    """

    system: str | None
    system_origin: str | None
    code: str | None
    contexts: frozenset[TrustContext]

    def __post_init__(self) -> None:
        """Validate the entry (data-model.md §3)."""
        if (self.system is None) == (self.system_origin is None):
            msg = "set exactly one of system and system_origin"
            raise ValueError(msg)
        if self.system is not None and ("|" in self.system or not is_absolute_uri(self.system)):
            msg = "system must be an absolute URI without '|'"
            raise ValueError(msg)
        if self.system_origin is not None and origin_of(self.system_origin) != self.system_origin:
            msg = "system_origin must be a normalised origin scheme://host[:port]"
            raise ValueError(msg)
        if self.code is not None and (not self.code or "|" in self.code):
            msg = "code must be non-empty and without '|'"
            raise ValueError(msg)
        if not self.contexts:
            msg = "contexts must not be empty"
            raise ValueError(msg)

    def matches(self, code: StateCode, context: TrustContext) -> bool:
        """Return whether this entry trusts ``code`` in ``context`` (data-model.md §3)."""
        if context not in self.contexts:
            return False
        if self.code is not None and self.code != code.code:
            return False
        if self.system is not None:
            return self.system == code.system
        return origin_of(code.system) == self.system_origin

    def to_json(self) -> dict[str, JsonValue]:
        """Return the stored JSON form (client registry column ``app_state_trust``)."""
        contexts: list[JsonValue] = [c.value for c in sorted(self.contexts)]
        data: dict[str, JsonValue] = {"contexts": contexts}
        if self.system is not None:
            data["system"] = self.system
        if self.system_origin is not None:
            data["system_origin"] = self.system_origin
        if self.code is not None:
            data["code"] = self.code
        return data

    @classmethod
    def from_json(cls, data: Mapping[str, JsonValue]) -> StateCodeTrust:
        """Parse the stored JSON form.

        Raises:
            ValueError: When ``data`` is not a valid trust entry.
        """
        contexts = data.get("contexts")
        if not isinstance(contexts, list):
            msg = "contexts must be a list"
            raise ValueError(msg)
        values = [_optional_str(data, k) for k in ("system", "system_origin", "code")]
        return cls(
            values[0], values[1], values[2], frozenset(TrustContext(str(c)) for c in contexts)
        )


def _optional_str(data: Mapping[str, JsonValue], key: str) -> str | None:
    value = data.get(key)
    if value is None or isinstance(value, str):
        return value
    msg = f"{key} must be a string"
    raise ValueError(msg)


@dataclass(frozen=True, slots=True)
class AppStateRecord:
    """A stored App State record, **experimental** (data-model.md §2).

    Attributes:
        id: The server-assigned FHIR id.
        version: The version, starting at 1 (``meta.versionId`` is its decimal string).
        code: The record's single state code; never changes.
        subject: The absolute subject reference, or None for global state; never changes.
        resource: The stored ``Basic`` resource, including ``id`` and ``meta``.
        last_updated: When the record was created or last updated (UTC).
        fhir_base: The FHIR base URL the record was created through. Global records are
            scoped to it, so endpoints never share global state; None for records stored
            before it was recorded.
    """

    id: str
    version: int
    code: StateCode
    subject: str | None
    resource: Mapping[str, JsonValue]
    last_updated: datetime
    fhir_base: str | None = None

    def __post_init__(self) -> None:
        """Validate the id and version."""
        if not FHIR_ID.fullmatch(self.id):
            msg = "the record id is not a FHIR id"
            raise ValueError(msg)
        if self.version < 1:
            msg = "the record version starts at 1"
            raise ValueError(msg)

    @property
    def etag(self) -> str:
        """Return the weak ETag ``W/"<version>"`` (research R7)."""
        return f'W/"{self.version}"'

    def __repr__(self) -> str:
        """Leave out the stored resource and the subject (SC-007)."""
        return f"AppStateRecord(id={self.id!r}, version={self.version}, code={str(self.code)!r})"
