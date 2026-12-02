"""Immutable value objects for SMART App Launch scopes.

See https://hl7.org/fhir/smart-app-launch/scopes-and-launch-context.html.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Flag, StrEnum
from typing import ClassVar, Final, TypeAlias
from urllib.parse import quote

__all__ = [
    "Constraint",
    "CustomScope",
    "IdentityScope",
    "IdentityScopeName",
    "LaunchScope",
    "Permission",
    "RefreshScope",
    "RefreshScopeName",
    "ResourceScope",
    "Scope",
    "ScopeContext",
    "ScopeKind",
    "ScopeSyntax",
    "UnrecognizedScope",
]


class ScopeContext(StrEnum):
    """The access context of a resource scope (the part before ``/``)."""

    PATIENT = "patient"
    """Data about the patient in context."""
    USER = "user"
    """Data the authorizing user can access."""
    SYSTEM = "system"
    """Data the client system is pre-authorized for (backend services)."""


class ScopeSyntax(StrEnum):
    """The SMART scope syntax version a resource scope was written in."""

    V1 = "v1"
    """``.read`` / ``.write`` / ``.*`` (SMART v1)."""
    V2 = "v2"
    """``.cruds`` subsequences with optional query constraints (SMART v2)."""


class ScopeKind(StrEnum):
    """Classification of a scope token (FR-002)."""

    RESOURCE = "resource"
    LAUNCH = "launch"
    IDENTITY = "identity"
    REFRESH = "refresh"
    CUSTOM = "custom"
    UNRECOGNIZED = "unrecognized"


class IdentityScopeName(StrEnum):
    """OpenID Connect / SMART identity scopes."""

    OPENID = "openid"
    FHIR_USER = "fhirUser"
    PROFILE = "profile"


class RefreshScopeName(StrEnum):
    """Scopes that request a refresh token."""

    OFFLINE = "offline_access"
    ONLINE = "online_access"


class Permission(Flag):
    """SMART v2 permissions. The canonical order is ``c r u d s``.

    Example:
        >>> Permission.from_letters("rs")
        <Permission.R|S: 18>
        >>> (Permission.R | Permission.S).to_letters()
        'rs'
    """

    NONE = 0
    C = 1
    """create"""
    R = 2
    """read (read, vread, instance history)"""
    U = 4
    """update (update, patch)"""
    D = 8
    """delete"""
    S = 16
    """search (type/system search and history)"""

    @classmethod
    def from_letters(cls, letters: str) -> Permission:
        """Build a permission set from an in-order subsequence of ``cruds``.

        Raises:
            ValueError: If ``letters`` is empty, out of order, repeats a letter, or contains a
                letter that is not one of ``c r u d s``.
        """
        result = cls.NONE
        position = -1
        for letter in letters:
            index = _LETTERS.find(letter)
            if index < 0 or index <= position:
                msg = f"not an in-order subsequence of 'cruds': {letters!r}"
                raise ValueError(msg)
            position = index
            result |= _ORDER[index]
        if not result:
            msg = "permissions must not be empty"
            raise ValueError(msg)
        return result

    def to_letters(self) -> str:
        """Return the permissions as letters in canonical ``cruds`` order."""
        return "".join(letter for letter, p in zip(_LETTERS, _ORDER, strict=True) if p in self)


_LETTERS: Final = "cruds"
_ORDER: Final = (Permission.C, Permission.R, Permission.U, Permission.D, Permission.S)

_V1_TO_PERMISSION: Final[dict[str, Permission]] = {
    "read": Permission.R | Permission.S,
    "write": Permission.C | Permission.U | Permission.D,
    "*": Permission.C | Permission.R | Permission.U | Permission.D | Permission.S,
}
_PERMISSION_TO_V1: Final[dict[Permission, str]] = {v: k for k, v in _V1_TO_PERMISSION.items()}

# RFC 6749 §3.3 NQCHAR minus the characters that are structural inside a constraint.
_SAFE_CONSTRAINT_CHARS: Final = "".join(
    chr(c) for c in range(0x21, 0x7F) if chr(c) not in '"\\%&' and not chr(c).isalnum()
)


def encode_component(text: str) -> str:
    r"""Percent-encode ``text`` so that it survives as one constraint name or value.

    Only ``%``, ``&``, ``"``, ``\``, whitespace, control characters and non-ASCII characters are
    encoded (non-ASCII as UTF-8). This means ``parse(render(x)) == x``.
    """
    return quote(text, safe=_SAFE_CONSTRAINT_CHARS)


def v1_permission(suffix: str) -> Permission | None:
    """Map a SMART v1 permission suffix (``read``, ``write``, ``*``) to v2 permissions."""
    return _V1_TO_PERMISSION.get(suffix)


@dataclass(frozen=True, slots=True, order=True)
class Constraint:
    """One ``name=value`` pair from a granular (query-parameter) scope.

    Both parts are stored percent-decoded (decoded exactly once).
    """

    name: str
    value: str

    def __post_init__(self) -> None:
        if not self.name or not self.value:
            msg = "constraint name and value must be non-empty"
            raise ValueError(msg)

    @property
    def experimental(self) -> bool:
        """Return True for modifiers (``:``), chained parameters (``.``) and ``_filter``.

        The IG marks these as experimental.
        """
        return ":" in self.name or "." in self.name or self.name == "_filter"

    def __str__(self) -> str:
        return f"{encode_component(self.name)}={encode_component(self.value)}"


@dataclass(frozen=True, slots=True)
class ResourceScope:
    """A SMART resource scope such as ``patient/Observation.rs?category=...``.

    Attributes:
        context: ``patient``, ``user`` or ``system``.
        resource_type: A FHIR resource type name, or ``"*"`` for every type (including future
            ones).
        permissions: A non-empty set of permissions.
        constraints: Query constraints combined with AND. An empty set means unconstrained.
        syntax: The syntax the scope was written in. It is presentation-only and ignored for
            equality, because ``.read`` and ``.rs`` mean the same thing.
        raw: The original token. It is ignored for equality and hashing.
    """

    kind: ClassVar[ScopeKind] = ScopeKind.RESOURCE

    context: ScopeContext
    resource_type: str
    permissions: Permission
    constraints: frozenset[Constraint] = frozenset()
    syntax: ScopeSyntax = field(default=ScopeSyntax.V2, compare=False, hash=False)
    raw: str = field(default="", compare=False, hash=False, repr=False)

    def __post_init__(self) -> None:
        if not self.permissions:
            msg = "a resource scope needs at least one permission"
            raise ValueError(msg)
        if not self.resource_type:
            msg = "a resource scope needs a resource type or '*'"
            raise ValueError(msg)

    @property
    def is_wildcard(self) -> bool:
        """Return True if the scope applies to every resource type."""
        return self.resource_type == "*"

    @property
    def is_constrained(self) -> bool:
        """Return True if the scope carries query constraints."""
        return bool(self.constraints)

    @property
    def experimental(self) -> bool:
        """Return True if any constraint uses an experimental feature."""
        return any(c.experimental for c in self.constraints)

    def covers(self, other: ResourceScope) -> bool:
        """Return whether this scope grants at least everything ``other`` grants.

        A scope covers ``other`` when the contexts are equal, the type is ``*`` or the same,
        the permissions are a superset, and the constraints are a subset (fewer AND terms means
        broader).
        """
        return (
            self.context is other.context
            and (self.is_wildcard or self.resource_type == other.resource_type)
            and (other.permissions & self.permissions) == other.permissions
            and self.constraints <= other.constraints
        )

    def to_v2(self) -> str:
        """Render the scope in SMART v2 syntax."""
        base = f"{self.context}/{self.resource_type}.{self.permissions.to_letters()}"
        if not self.constraints:
            return base
        return base + "?" + "&".join(str(c) for c in sorted(self.constraints))

    def to_v1(self) -> str | None:
        """Render the scope in SMART v1 syntax.

        Returns None when the scope has no exact v1 equivalent.
        """
        suffix = _PERMISSION_TO_V1.get(self.permissions)
        if suffix is None or self.constraints:
            return None
        return f"{self.context}/{self.resource_type}.{suffix}"

    def __str__(self) -> str:
        if self.syntax is ScopeSyntax.V1:
            v1 = self.to_v1()
            if v1 is not None:
                return v1
        return self.to_v2()


@dataclass(frozen=True, slots=True)
class LaunchScope:
    """A launch-context scope: ``launch``, ``launch/<type>`` or ``launch/<type>?role=<role>``.

    Attributes:
        context_type: None for the bare EHR ``launch`` scope, otherwise a lowercase type name
            such as ``patient``.
        role: An optional role, at most one per scope.
        raw: The original token. It is ignored for equality and hashing.
    """

    kind: ClassVar[ScopeKind] = ScopeKind.LAUNCH

    context_type: str | None = None
    role: str | None = None
    raw: str = field(default="", compare=False, hash=False, repr=False)

    def __str__(self) -> str:
        if self.context_type is None:
            return "launch"
        text = f"launch/{self.context_type}"
        if self.role is not None:
            text += f"?role={encode_component(self.role)}"
        return text


@dataclass(frozen=True, slots=True)
class IdentityScope:
    """``openid``, ``fhirUser`` or ``profile``."""

    kind: ClassVar[ScopeKind] = ScopeKind.IDENTITY
    name: IdentityScopeName

    def __str__(self) -> str:
        return str(self.name)


@dataclass(frozen=True, slots=True)
class RefreshScope:
    """``offline_access`` or ``online_access``."""

    kind: ClassVar[ScopeKind] = ScopeKind.REFRESH
    name: RefreshScopeName

    def __str__(self) -> str:
        return str(self.name)


@dataclass(frozen=True, slots=True)
class CustomScope:
    """An extension scope: a token that starts with ``__``, or an absolute URI.

    The value is kept verbatim.
    """

    kind: ClassVar[ScopeKind] = ScopeKind.CUSTOM
    value: str

    def __str__(self) -> str:
        return self.value


@dataclass(frozen=True, slots=True)
class UnrecognizedScope:
    """A syntactically valid token that is not a SMART, OIDC or extension scope.

    Negotiation grants it only if both the server and the client allow it (FR-014b).
    """

    kind: ClassVar[ScopeKind] = ScopeKind.UNRECOGNIZED
    value: str

    def __str__(self) -> str:
        return self.value


Scope: TypeAlias = (
    ResourceScope | LaunchScope | IdentityScope | RefreshScope | CustomScope | UnrecognizedScope
)
"""Any parsed scope."""
