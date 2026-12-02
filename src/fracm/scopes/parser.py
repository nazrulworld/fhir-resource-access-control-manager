"""Parse SMART App Launch scope strings (FR-001 to FR-009).

See https://hl7.org/fhir/smart-app-launch/scopes-and-launch-context.html and RFC 6749 §3.3.

Example:
    >>> from fracm.scopes import parse_scopes
    >>> s = parse_scopes("launch/patient patient/Observation.rs openid fhirUser")
    >>> sorted(str(scope.kind) for scope in s)
    ['identity', 'identity', 'launch', 'resource']
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final
from urllib.parse import unquote

from fracm.fhir import FhirVersion, is_resource_type
from fracm.scopes import _grammar as g
from fracm.scopes.errors import IssueSeverity, ReasonCode, ScopeIssue, ScopeSyntaxError
from fracm.scopes.model import (
    Constraint,
    CustomScope,
    IdentityScope,
    IdentityScopeName,
    LaunchScope,
    Permission,
    RefreshScope,
    RefreshScopeName,
    ResourceScope,
    Scope,
    ScopeContext,
    ScopeSyntax,
    UnrecognizedScope,
    v1_permission,
)
from fracm.scopes.scope_set import ScopeSet, syntax_of

__all__ = ["ParseOptions", "parse_scope", "parse_scopes"]

_CONTEXTS: Final = frozenset(c.value for c in ScopeContext)
_IDENTITY: Final = {n.value: n for n in IdentityScopeName}
_REFRESH: Final = {n.value: n for n in RefreshScopeName}


@dataclass(frozen=True, slots=True)
class ParseOptions:
    """Options that control parsing.

    Attributes:
        fhir_version: The FHIR release used to validate resource type names.
        validate_resource_types: When False, any name matching ``[A-Z][A-Za-z]*`` is accepted.
        max_scopes: The maximum number of tokens in one scope string.
        max_length: The maximum length of a scope string, in characters.
    """

    fhir_version: FhirVersion = FhirVersion.R4
    validate_resource_types: bool = True
    max_scopes: int = 1000
    max_length: int = 32768


DEFAULT_PARSE_OPTIONS: Final = ParseOptions()


def _fail(token: str, code: ReasonCode, message: str) -> ScopeSyntaxError:
    return ScopeSyntaxError(ScopeIssue(token, code, IssueSeverity.ERROR, message))


def _warn(token: str, code: ReasonCode, message: str) -> ScopeIssue:
    return ScopeIssue(token, code, IssueSeverity.WARNING, message)


def _decode(token: str, text: str) -> str:
    """Percent-decode ``text`` exactly once, rejecting malformed escapes and invalid UTF-8."""
    if g.BAD_PERCENT.search(text):
        raise _fail(token, ReasonCode.INVALID_CONSTRAINT, "malformed percent-encoding")
    try:
        return unquote(text, errors="strict")
    except UnicodeDecodeError:
        raise _fail(
            token, ReasonCode.INVALID_CONSTRAINT, "percent-encoding is not valid UTF-8"
        ) from None


def _parse_query(token: str, query: str) -> list[tuple[str, str]]:
    """Split ``a=b&c=d`` into decoded pairs. Empty names or values are rejected."""
    if not query:
        raise _fail(token, ReasonCode.INVALID_CONSTRAINT, "empty query after '?'")
    pairs: list[tuple[str, str]] = []
    for part in query.split("&"):
        name, sep, value = part.partition("=")
        if not sep or not name or not value:
            raise _fail(token, ReasonCode.INVALID_CONSTRAINT, f"expected name=value, got {part!r}")
        pairs.append((_decode(token, name), _decode(token, value)))
    return pairs


def _parse_permissions(token: str, letters: str) -> Permission:
    if not letters:
        raise _fail(token, ReasonCode.EMPTY_PERMISSIONS, "no permissions after '.'")
    if any(ch not in "cruds" for ch in letters):
        raise _fail(
            token, ReasonCode.INVALID_PERMISSIONS, "permissions must be letters from 'cruds'"
        )
    if len(set(letters)) != len(letters):
        raise _fail(token, ReasonCode.DUPLICATE_PERMISSIONS, "a permission letter is repeated")
    try:
        return Permission.from_letters(letters)
    except ValueError:
        raise _fail(
            token, ReasonCode.PERMISSIONS_OUT_OF_ORDER, "permissions not in c-r-u-d-s order"
        ) from None


def _parse_resource(
    token: str,
    ctx: str,
    rtype: str,
    perm: str,
    query: str | None,
    options: ParseOptions,
    warnings: list[ScopeIssue],
) -> ResourceScope:
    if ctx not in _CONTEXTS:
        raise _fail(
            token, ReasonCode.UNKNOWN_CONTEXT, "context must be 'patient', 'user' or 'system'"
        )
    if not rtype:
        raise _fail(token, ReasonCode.MISSING_RESOURCE_TYPE, "missing resource type")
    if not g.RESOURCE_TYPE_SHAPE.fullmatch(rtype) or (
        options.validate_resource_types
        and rtype != "*"
        and not is_resource_type(rtype, options.fhir_version)
    ):
        raise _fail(
            token,
            ReasonCode.UNKNOWN_RESOURCE_TYPE,
            f"{rtype!r} is not a FHIR {options.fhir_version} resource type",
        )

    v1 = v1_permission(perm)
    if v1 is not None and query is None:
        return ResourceScope(ScopeContext(ctx), rtype, v1, syntax=ScopeSyntax.V1, raw=token)
    if v1 is not None:
        raise _fail(
            token, ReasonCode.INVALID_PERMISSIONS, "v1 permissions cannot carry constraints"
        )

    permissions = _parse_permissions(token, perm)
    constraints: frozenset[Constraint] = frozenset()
    if query is not None:
        pairs = _parse_query(token, query)
        for name, _ in pairs:
            if not g.PARAM_NAME.fullmatch(name):
                raise _fail(
                    token, ReasonCode.INVALID_CONSTRAINT, f"invalid parameter name {name!r}"
                )
        constraints = frozenset(Constraint(n, v) for n, v in pairs)
        if rtype == "*":
            warnings.append(
                _warn(
                    token,
                    ReasonCode.WILDCARD_WITH_CONSTRAINT,
                    "constraint on '*' applies to every resource type",
                )
            )
        if any(c.experimental for c in constraints):
            warnings.append(
                _warn(
                    token,
                    ReasonCode.EXPERIMENTAL_CONSTRAINT,
                    "modifiers, chaining and _filter are experimental in SMART v2.2.0",
                )
            )
    return ResourceScope(ScopeContext(ctx), rtype, permissions, constraints, raw=token)


def _parse_launch(token: str) -> LaunchScope:
    match = g.LAUNCH.fullmatch(token)
    if match is None:
        raise _fail(token, ReasonCode.INVALID_LAUNCH_SCOPE, "malformed launch scope")
    ltype, query = match.group("type"), match.group("query")
    if ltype is None:
        return LaunchScope(raw=token)
    if not g.LAUNCH_TYPE.fullmatch(ltype):
        if g.LAUNCH_TYPE_ANY_CASE.fullmatch(ltype):
            raise _fail(
                token, ReasonCode.LAUNCH_TYPE_NOT_LOWERCASE, "launch context types are lowercase"
            )
        raise _fail(token, ReasonCode.INVALID_LAUNCH_SCOPE, f"invalid launch type {ltype!r}")
    if query is None:
        return LaunchScope(ltype, raw=token)
    pairs = _parse_query(token, query)
    if any(name != "role" for name, _ in pairs):
        raise _fail(
            token, ReasonCode.INVALID_LAUNCH_SCOPE, "only 'role' is allowed on a launch scope"
        )
    if len(pairs) > 1:
        raise _fail(token, ReasonCode.MULTIPLE_ROLES, "a launch scope carries at most one role")
    role = pairs[0][1]
    if role not in g.IG_DEFINED_ROLES and not g.is_absolute_uri(role):
        raise _fail(
            token,
            ReasonCode.INVALID_ROLE,
            "role must be an absolute URI unless the IG defines it",
        )
    return LaunchScope(ltype, role, raw=token)


def _is_launch_family(token: str) -> bool:
    return token == "launch" or (token.startswith("launch") and token[6:7] in {"/", "?"})


def _parse_smart_core(
    token: str, body: str, options: ParseOptions, warnings: list[ScopeIssue]
) -> Scope | None:
    """Parse a resource or launch scope from ``body``. Returns None if it is neither."""
    shape = g.RESOURCE_SHAPE.fullmatch(body)
    if shape is not None and shape.group("ctx").lower() in _CONTEXTS:
        return _parse_resource(
            token,
            shape.group("ctx"),
            shape.group("type"),
            shape.group("perm"),
            shape.group("query"),
            options,
            warnings,
        )
    if _is_launch_family(body):
        launch = _parse_launch(body)
        return LaunchScope(launch.context_type, launch.role, raw=token)
    return None


def _parse(token: str, options: ParseOptions, warnings: list[ScopeIssue]) -> Scope:
    if not g.NQCHAR_TOKEN.fullmatch(token):
        raise _fail(
            token,
            ReasonCode.INVALID_CHARACTERS,
            "scope tokens are printable ASCII without space, '\"' or '\\' (RFC 6749 §3.3)",
        )

    if token.startswith(g.SMART_URI_PREFIX):
        scope = _parse_smart_core(token, token[len(g.SMART_URI_PREFIX) :], options, warnings)
        if scope is None:
            raise _fail(
                token, ReasonCode.UNRECOGNIZED_SCOPE, "not a SMART scope after the URI prefix"
            )
        return scope
    if token.startswith(g.OIDC_URI_PREFIX):
        name = _IDENTITY.get(token[len(g.OIDC_URI_PREFIX) :])
        if name is None:
            raise _fail(
                token, ReasonCode.UNRECOGNIZED_SCOPE, "not an OpenID scope after the URI prefix"
            )
        return IdentityScope(name)

    scope = _parse_smart_core(token, token, options, warnings)
    if scope is not None:
        return scope
    if token in _IDENTITY:
        return IdentityScope(_IDENTITY[token])
    if token in _REFRESH:
        return RefreshScope(_REFRESH[token])
    if (token.startswith("__") and len(token) > 2) or g.is_absolute_uri(token):
        return CustomScope(token)
    return UnrecognizedScope(token)


def parse_scope(token: str, /, *, options: ParseOptions = DEFAULT_PARSE_OPTIONS) -> Scope:
    """Parse a single scope token.

    Args:
        token: One scope token. It must not contain whitespace.
        options: Parsing options.

    Returns:
        The parsed scope. Warnings are discarded; use :func:`parse_scopes` to keep them.

    Raises:
        ScopeSyntaxError: If the token is invalid. ``exc.issue.code`` says why.
    """
    return _parse(token, options, [])


def parse_scopes(value: str, /, *, options: ParseOptions = DEFAULT_PARSE_OPTIONS) -> ScopeSet:
    """Parse a space-separated scope string into a :class:`ScopeSet`.

    Invalid tokens do not stop parsing. Each one is reported in ``ScopeSet.issues`` with a
    reason code (FR-006). An empty or whitespace-only string produces an empty set.

    Args:
        value: The raw ``scope`` value from an authorization or token request.
        options: Parsing options.

    Returns:
        The valid scopes, plus issues (errors for rejected tokens, and warnings).
    """
    if len(value) > options.max_length:
        return ScopeSet(
            issues=(
                ScopeIssue(
                    "",
                    ReasonCode.SCOPE_STRING_TOO_LONG,
                    IssueSeverity.ERROR,
                    f"scope string longer than {options.max_length} characters",
                ),
            )
        )
    tokens = value.split()
    if len(tokens) > options.max_scopes:
        return ScopeSet(
            issues=(
                ScopeIssue(
                    "",
                    ReasonCode.TOO_MANY_SCOPES,
                    IssueSeverity.ERROR,
                    f"more than {options.max_scopes} scopes",
                ),
            )
        )

    issues: list[ScopeIssue] = []
    if any(ch.isspace() and ch != " " for ch in value):
        issues.append(
            _warn("", ReasonCode.NON_SPACE_SEPARATOR, "scopes should be separated by spaces only")
        )
    scopes: list[Scope] = []
    for token in tokens:
        try:
            scopes.append(_parse(token, options, issues))
        except ScopeSyntaxError as exc:
            issues.append(exc.issue)

    result = frozenset(scopes)
    if IdentityScope(IdentityScopeName.FHIR_USER) in result and (
        IdentityScope(IdentityScopeName.OPENID) not in result
    ):
        issues.append(
            _warn(
                "fhirUser",
                ReasonCode.FHIRUSER_WITHOUT_OPENID,
                "fhirUser has no effect without openid",
            )
        )
    return ScopeSet(result, tuple(issues), syntax_of(result))
