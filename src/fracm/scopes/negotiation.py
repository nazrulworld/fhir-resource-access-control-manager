"""Negotiate the granted scope set, and check refresh-time scope requests (FR-014 to FR-019).

Example:
    >>> from fracm.scopes import negotiate, parse_scopes
    >>> result = negotiate("patient/*.cruds offline_access",
    ...                    allowed=parse_scopes("patient/*.rs offline_access"))
    >>> result.scope_string
    'offline_access patient/*.rs'
    >>> [str(d.code) for d in result.dropped]
    ['permissions-reduced-by-client-policy']
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from enum import StrEnum
from typing import Final, TypeAlias

from fracm.fhir import FhirVersion
from fracm.scopes.errors import (
    InvalidScopeError,
    IssueSeverity,
    ReasonCode,
    ScopeIssue,
    ScopeNotSubsetError,
)
from fracm.scopes.model import (
    IdentityScopeName,
    LaunchScope,
    RefreshScope,
    RefreshScopeName,
    ResourceScope,
    Scope,
    ScopeContext,
    UnrecognizedScope,
)
from fracm.scopes.parser import ParseOptions, parse_scopes
from fracm.scopes.render import canonicalize, render_scopes, sort_key
from fracm.scopes.scope_set import ScopeSet

__all__ = [
    "Consent",
    "Drop",
    "LaunchRequirements",
    "NegotiationOptions",
    "NegotiationPolicy",
    "NegotiationResult",
    "check_refresh_scope",
    "negotiate",
]


class NegotiationPolicy(StrEnum):
    """How to treat malformed or unsupported requested scopes (FR-016)."""

    LENIENT = "lenient"
    """Drop and report them, and grant the rest (default)."""
    STRICT = "strict"
    """Reject the whole request with :class:`InvalidScopeError` (``invalid_scope``)."""


@dataclass(frozen=True, slots=True)
class NegotiationOptions:
    """Options for :func:`negotiate`. Pass different options per client to override policy.

    Attributes:
        policy: Lenient (default) or strict handling of invalid or unsupported scopes.
        prefer_offline: When both ``offline_access`` and ``online_access`` would be granted,
            keep ``offline_access`` (True) or ``online_access`` (False).
        fhir_version: Used when ``requested`` is a string that must be parsed.
        validate_resource_types: Used when ``requested`` is a string that must be parsed.
    """

    policy: NegotiationPolicy = NegotiationPolicy.LENIENT
    prefer_offline: bool = True
    fhir_version: FhirVersion = FhirVersion.R4
    validate_resource_types: bool = True


DEFAULT_NEGOTIATION_OPTIONS: Final = NegotiationOptions()


@dataclass(frozen=True, slots=True)
class Drop:
    """A requested scope that was not granted, or was granted in reduced form.

    Attributes:
        requested: The requested scope, or the raw token if it was invalid.
        code: Why it was dropped or reduced.
        granted_instead: What was granted in its place. Empty if it was dropped entirely.
    """

    requested: Scope | str
    code: ReasonCode
    granted_instead: tuple[Scope, ...] = ()


@dataclass(frozen=True, slots=True)
class LaunchRequirements:
    """What the authorization server must establish for the granted scopes (FR-019).

    Every field is derived from the **granted** set only.
    """

    ehr_launch: bool = False
    """Bare ``launch`` was granted: resolve the EHR launch context."""
    patient: bool = False
    """``launch/patient`` or any ``patient/`` resource scope was granted."""
    encounter: bool = False
    """``launch/encounter`` was granted."""
    other: frozenset[LaunchScope] = frozenset()
    """Other granted ``launch/<type>`` scopes."""
    id_token: bool = False
    """``openid`` was granted."""
    fhir_user_claim: bool = False
    """Both ``openid`` and ``fhirUser`` were granted."""
    refresh: RefreshScopeName | None = None
    """The kind of refresh token to issue, if any."""


@dataclass(frozen=True, slots=True)
class NegotiationResult:
    """The outcome of :func:`negotiate`.

    Attributes:
        granted: The canonical granted scopes.
        dropped: Requested scopes that were dropped or reduced, with reasons.
        requirements: The launch, identity and refresh requirements.
        scope_string: The value for the token response ``scope``. It uses v1 syntax when the
            request used v1 syntax (FR-017).
        issues: Parse issues from the request, plus negotiation warnings.
    """

    granted: ScopeSet
    dropped: tuple[Drop, ...]
    requirements: LaunchRequirements
    scope_string: str
    issues: tuple[ScopeIssue, ...] = ()


Consent: TypeAlias = Callable[[Scope], bool] | ScopeSet
"""Either a predicate approving individual scopes, or the set of scopes the user approved."""


def _intersect(req: ResourceScope, pol: ResourceScope) -> ResourceScope | None:
    """Return the largest scope covered by both ``req`` and ``pol``, or None if there is none.

    Both scopes must have the same context. Callers filter by context first.
    """
    if req.is_wildcard:
        rtype = pol.resource_type
    elif pol.is_wildcard or pol.resource_type == req.resource_type:
        rtype = req.resource_type
    else:
        return None
    perms = req.permissions & pol.permissions
    if not perms:
        return None
    rc, pc = req.constraints, pol.constraints
    if rc and pc and not (rc <= pc or pc <= rc):
        return None
    return ResourceScope(req.context, rtype, perms, rc | pc, req.syntax)


@dataclass(frozen=True, slots=True)
class _Codes:
    none: ReasonCode
    permissions: ReasonCode


_CLIENT: Final = _Codes(
    ReasonCode.NOT_ALLOWED_FOR_CLIENT, ReasonCode.PERMISSIONS_REDUCED_BY_CLIENT_POLICY
)
_SERVER: Final = _Codes(
    ReasonCode.NOT_SUPPORTED_BY_SERVER, ReasonCode.PERMISSIONS_REDUCED_BY_SERVER
)
_CONSENT: Final = _Codes(ReasonCode.CONSENT_DENIED, ReasonCode.CONSENT_DENIED)


def _reduction_code(req: ResourceScope, pieces: list[ResourceScope], codes: _Codes) -> ReasonCode:
    if codes is _CONSENT:
        return ReasonCode.CONSENT_DENIED
    if req.is_wildcard and not any(p.is_wildcard for p in pieces):
        return ReasonCode.WILDCARD_NARROWED
    if any(p.constraints != req.constraints for p in pieces):
        return ReasonCode.CONSTRAINTS_NARROWED
    return codes.permissions


def _restrict(scope: Scope, policy: ScopeSet, codes: _Codes) -> tuple[list[Scope], Drop | None]:
    """Restrict one scope to what ``policy`` permits."""
    if not isinstance(scope, ResourceScope):
        if scope in policy:
            return [scope], None
        code = ReasonCode.INVALID_IN_REQUEST if isinstance(scope, UnrecognizedScope) else codes.none
        return [], Drop(scope, code)
    pieces = [p for pol in policy.resource_scopes(scope.context) if (p := _intersect(scope, pol))]
    if not pieces:
        return [], Drop(scope, codes.none)
    if any(p.covers(scope) for p in pieces):
        return [scope], None
    pieces.sort(key=sort_key)
    return list(pieces), Drop(scope, _reduction_code(scope, pieces, codes), tuple(pieces))


def _apply(
    scopes: Iterable[Scope], policy: ScopeSet, codes: _Codes, dropped: list[Drop]
) -> list[Scope]:
    out: list[Scope] = []
    for scope in scopes:
        kept, drop = _restrict(scope, policy, codes)
        out.extend(kept)
        if drop is not None:
            dropped.append(drop)
    return out


def _apply_consent(scopes: list[Scope], consent: Consent, dropped: list[Drop]) -> list[Scope]:
    if isinstance(consent, ScopeSet):
        return _apply(scopes, consent, _CONSENT, dropped)
    out: list[Scope] = []
    for scope in scopes:
        if consent(scope):
            out.append(scope)
        else:
            dropped.append(Drop(scope, ReasonCode.CONSENT_DENIED))
    return out


def _resolve_refresh(scopes: list[Scope], prefer_offline: bool, dropped: list[Drop]) -> list[Scope]:
    offline, online = RefreshScope(RefreshScopeName.OFFLINE), RefreshScope(RefreshScopeName.ONLINE)
    if offline not in scopes or online not in scopes:
        return scopes
    keep, lose = (offline, online) if prefer_offline else (online, offline)
    dropped.append(Drop(lose, ReasonCode.SUPERSEDED, (keep,)))
    return [s for s in scopes if s != lose]


def _requirements(granted: ScopeSet) -> LaunchRequirements:
    launches = granted.launch_scopes()
    types = {launch.context_type for launch in launches}
    openid = granted.has_identity(IdentityScopeName.OPENID)
    refresh = next(
        (n for n in RefreshScopeName if granted.has_refresh(n)),
        None,
    )
    return LaunchRequirements(
        ehr_launch=None in types,
        patient="patient" in types or bool(granted.resource_scopes(ScopeContext.PATIENT)),
        encounter="encounter" in types,
        other=frozenset(
            launch
            for launch in launches
            if launch.context_type not in {None, "patient", "encounter"}
        ),
        id_token=openid,
        fhir_user_claim=openid and granted.has_identity(IdentityScopeName.FHIR_USER),
        refresh=refresh,
    )


def _warnings(granted: ScopeSet, existing: tuple[ScopeIssue, ...]) -> tuple[ScopeIssue, ...]:
    issues = list(existing)
    if granted.has_identity(IdentityScopeName.FHIR_USER) and not granted.has_identity(
        IdentityScopeName.OPENID
    ):
        warning = ScopeIssue(
            "fhirUser",
            ReasonCode.FHIRUSER_WITHOUT_OPENID,
            IssueSeverity.WARNING,
            "fhirUser has no effect without openid",
        )
        if warning not in issues:
            issues.append(warning)
    return tuple(issues)


def _as_scope_set(value: str | ScopeSet, options: NegotiationOptions) -> ScopeSet:
    if isinstance(value, ScopeSet):
        return value
    return parse_scopes(
        value,
        options=ParseOptions(
            fhir_version=options.fhir_version,
            validate_resource_types=options.validate_resource_types,
        ),
    )


_STRICT_CODES: Final = frozenset(
    {ReasonCode.INVALID_IN_REQUEST, ReasonCode.NOT_SUPPORTED_BY_SERVER}
)


def negotiate(
    requested: str | ScopeSet,
    *,
    allowed: ScopeSet,
    supported: ScopeSet | None = None,
    consent: Consent | None = None,
    options: NegotiationOptions = DEFAULT_NEGOTIATION_OPTIONS,
) -> NegotiationResult:
    """Compute the scopes to grant.

    A requested scope is granted only to the extent that the client's ``allowed`` scopes, the
    server's ``supported`` scopes and the user's ``consent`` all cover it. A wildcard stays a
    wildcard only if the policy also has a wildcard for that context (FR-014a). An
    :class:`UnrecognizedScope` is granted only if it is listed explicitly (FR-014b).

    Args:
        requested: The raw ``scope`` request parameter, or an already-parsed set.
        allowed: The scopes the client is registered for.
        supported: The scopes the server supports. None means no server-level limit.
        consent: The user's decision, as a predicate or as an approved scope set. None means
            everything is approved.
        options: Policy options. Pass different options per client to override the default.

    Returns:
        The canonical granted set, the drops, the launch requirements and the response string.

    Raises:
        InvalidScopeError: Under ``NegotiationPolicy.STRICT``, if any requested token is
            malformed, unrecognized and not allowed, or not supported by the server.
    """
    request = _as_scope_set(requested, options)
    dropped = [Drop(issue.token, ReasonCode.INVALID_IN_REQUEST) for issue in request.errors]

    scopes: list[Scope] = sorted(request, key=sort_key)
    scopes = _apply(scopes, allowed, _CLIENT, dropped)
    if supported is not None:
        scopes = _apply(scopes, supported, _SERVER, dropped)

    if options.policy is NegotiationPolicy.STRICT and any(d.code in _STRICT_CODES for d in dropped):
        raise InvalidScopeError(
            request.errors, tuple(d for d in dropped if d.code in _STRICT_CODES)
        )

    if consent is not None:
        scopes = _apply_consent(scopes, consent, dropped)
    scopes = _resolve_refresh(scopes, options.prefer_offline, dropped)

    granted = canonicalize(ScopeSet(frozenset(scopes), (), request.requested_syntax))
    return NegotiationResult(
        granted=granted,
        dropped=tuple(dropped),
        requirements=_requirements(granted),
        scope_string=render_scopes(granted, syntax=request.requested_syntax),
        issues=_warnings(granted, request.issues),
    )


def check_refresh_scope(requested: str | ScopeSet | None, *, original: ScopeSet) -> ScopeSet:
    """Validate the ``scope`` parameter of a refresh-token request (FR-018).

    Args:
        requested: The requested scopes. None or empty means "same as the original".
        original: The scopes of the original grant.

    Returns:
        The (possibly narrowed) scope set for the new access token.

    Raises:
        InvalidScopeError: If ``requested`` contains malformed tokens.
        ScopeNotSubsetError: If ``requested`` asks for anything the original did not grant.
    """
    if requested is None or (isinstance(requested, str) and not requested.strip()):
        return original
    request = requested if isinstance(requested, ScopeSet) else parse_scopes(requested)
    if request.errors:
        raise InvalidScopeError(
            request.errors,
            tuple(Drop(i.token, ReasonCode.INVALID_IN_REQUEST) for i in request.errors),
        )
    if not request:
        return original
    excess = tuple(sorted((s for s in request if not original.covers_scope(s)), key=sort_key))
    if excess:
        raise ScopeNotSubsetError(excess)
    return canonicalize(request)
