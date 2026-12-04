"""The guard's decision for one HTTP request (contracts/http-behaviour.md; research R3-R10)."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Final
from urllib.parse import parse_qsl, urlencode

from fracm.fhir import patient_compartment
from fracm.guard.context import AccessContext, PatientMembership, SearchConstraint
from fracm.guard.errors import IssueCode, ReasonCode, bearer_challenge
from fracm.guard.events import GuardEvent, GuardEventType, dispatch
from fracm.guard.narrowing import CannotProve, OutsideGrant, narrow_granular, narrow_patient_search
from fracm.guard.policies import AllowAll, RefuseAll
from fracm.guard.request import MalformedRequest, parse_fhir_request
from fracm.guard.validation import AuthorizationServerUnavailable, TokenRejected
from fracm.guard.writes import InvalidWrite, WriteRefused, check_write
from fracm.scopes import AccessOutcome, Interaction, Permission, ScopeContext, check_access
from fracm.storage.ports import SystemClock

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from fracm.config import GuardEndpoint, GuardSettings
    from fracm.guard.context import EnforcementCapabilities, RequiredConstraint
    from fracm.guard.events import GuardEventListener
    from fracm.guard.policies import OperationPolicy, SharedResourcePolicy, UserAccessPolicy
    from fracm.guard.request import FhirRequest, RequestParser
    from fracm.guard.validation import TokenValidator, ValidatedToken
    from fracm.scopes import AccessDecision
    from fracm.storage.ports import Clock

__all__ = ["Allow", "Guard", "GuardDecision", "HttpRequest", "Refuse"]

_POLICY_INTERACTIONS: Final = frozenset(
    {
        Interaction.OPERATION,
        Interaction.BATCH,
        Interaction.TRANSACTION,
        Interaction.SEARCH_SYSTEM,
        Interaction.HISTORY_SYSTEM,
    }
)
"""Interactions decided by the operation policy (FR-009)."""

_CONTEXT_ORDER: Final = (ScopeContext.SYSTEM, ScopeContext.PATIENT, ScopeContext.USER)
"""System grants are the client's own; patient grants need no policy; user grants need one."""

_PERMISSION_LETTER: Final = {
    Interaction.READ: "r",
    Interaction.VREAD: "r",
    Interaction.HISTORY_INSTANCE: "r",
    Interaction.SEARCH_TYPE: "s",
    Interaction.HISTORY_TYPE: "s",
    Interaction.CREATE: "c",
    Interaction.UPDATE: "u",
    Interaction.PATCH: "u",
    Interaction.DELETE: "d",
}


def _covering_context(
    token: ValidatedToken, interaction: Interaction, resource_type: str
) -> tuple[ScopeContext, AccessDecision] | None:
    """Return the first context whose granted scopes permit the request (FR-007)."""
    for context in _CONTEXT_ORDER:
        decision = check_access(
            token.scopes, context=context, interaction=interaction, resource_type=resource_type
        )
        if decision:
            return context, decision
    return None


def _insufficient(endpoint: GuardEndpoint, token: ValidatedToken, fhir: FhirRequest) -> Refuse:
    """403 ``insufficient_scope`` naming one v2 scope that would permit the request (FR-008)."""
    context = next(
        (
            c
            for c in (ScopeContext.PATIENT, ScopeContext.USER, ScopeContext.SYSTEM)
            if any(token.scopes.resource_scopes(c))
        ),
        ScopeContext.PATIENT,
    )
    assert fhir.interaction is not None  # noqa: S101
    needed = f"{context.value}/{fhir.resource_type}.{_PERMISSION_LETTER[fhir.interaction]}"
    challenge = bearer_challenge(endpoint.base_url, error="insufficient_scope", scope=needed)
    return Refuse(403, IssueCode.FORBIDDEN, ReasonCode.INSUFFICIENT_SCOPE, challenge)


def _user(token: ValidatedToken) -> str | None:
    """The user behind a token: ``fhirUser``, else the subject; None for backend services."""
    if token.subject == token.client_id:
        return None
    return token.fhir_user or token.subject


def _policy_refusal() -> Refuse:
    return Refuse(403, IssueCode.FORBIDDEN, ReasonCode.POLICY)


def _other_patient() -> Refuse:
    return Refuse(403, IssueCode.FORBIDDEN, ReasonCode.OTHER_PATIENT)


class _Refused(Exception):
    def __init__(self, refusal: Refuse) -> None:
        self.refusal = refusal


_READS: Final = frozenset(
    {Interaction.READ, Interaction.VREAD, Interaction.HISTORY_INSTANCE, Interaction.SEARCH_TYPE}
)
_WRITES: Final = frozenset({Interaction.CREATE, Interaction.UPDATE, Interaction.PATCH})
_INCLUDES: Final = frozenset({"_include", "_revinclude"})


def _granular(
    fhir: FhirRequest,
    token: ValidatedToken,
    decision: AccessDecision,
    endpoint: GuardEndpoint,
    params: tuple[tuple[str, str], ...] | None,
    required: list[RequiredConstraint],
) -> tuple[tuple[str, str], ...] | None:
    """Enforce a granular grant (FR-015, FR-016; research R7).

    Searches are narrowed when one FHIR search can express the grant; everything else (and
    inexpressible grants) becomes a required :class:`SearchConstraint`.
    """
    constraint = SearchConstraint(str(fhir.resource_type), decision.alternatives)
    if fhir.interaction is not Interaction.SEARCH_TYPE:
        required.append(constraint)
        return params
    try:
        return narrow_granular(fhir.params if params is None else params, decision.alternatives)
    except OutsideGrant:
        raise _Refused(_insufficient(endpoint, token, fhir)) from None
    except CannotProve:
        required.append(constraint)
        return params


def _write_needs_membership(fhir: FhirRequest, http: HttpRequest, patient: str) -> bool:
    """Check a write body (FR-013a); True when the result must be checked by the server."""
    content_type = http.headers.get("content-type", "application/fhir+json")
    try:
        return check_write(fhir, http.body or b"", content_type, patient)
    except WriteRefused:
        raise _Refused(_other_patient()) from None
    except InvalidWrite:
        raise _Refused(Refuse(400, IssueCode.INVALID, ReasonCode.MALFORMED)) from None


def _has_wildcard_read(token: ValidatedToken, context: ScopeContext) -> bool:
    return any(
        s.is_wildcard and Permission.R in s.permissions
        for s in token.scopes.resource_scopes(context)
    )


def _includes(
    fhir: FhirRequest, token: ValidatedToken, context: ScopeContext, endpoint: GuardEndpoint
) -> list[RequiredConstraint]:
    """Check ``_include`` / ``_revinclude`` targets as reads of their type (Edge Cases)."""
    required: list[RequiredConstraint] = []
    patient = token.launch.patient if context is ScopeContext.PATIENT else None
    for name, value in fhir.params:
        base, _, modifier = name.partition(":")
        if base not in _INCLUDES:
            continue
        parts = value.split(":")
        target = (parts[2] if len(parts) == 3 else None) if base == "_include" else parts[0]
        if modifier or value == "*" or len(parts) < 2 or target is None:
            if context is ScopeContext.PATIENT:
                raise _Refused(_other_patient())
            if not _has_wildcard_read(token, context):
                raise _Refused(
                    _insufficient(
                        endpoint,
                        token,
                        replace(fhir, resource_type="Resource", interaction=Interaction.READ),
                    )
                )
            continue
        read = replace(fhir, resource_type=target, interaction=Interaction.READ)
        decision = check_access(
            token.scopes, context=context, interaction=Interaction.READ, resource_type=target
        )
        if not decision:
            raise _Refused(_insufficient(endpoint, token, read))
        if decision.outcome is AccessOutcome.ALLOW_WITH_CONSTRAINTS:
            required.append(SearchConstraint(target, decision.alternatives))
        if patient is None:
            continue
        if target == "Patient" or target in patient_compartment(fhir.fhir_version):
            required.append(PatientMembership(patient, target))
        elif not any(not s.is_wildcard for s in decision.matched):
            raise _Refused(_insufficient(endpoint, token, read))
    return required


_FORM: Final = "application/x-www-form-urlencoded"
_TOKEN_PARAM: Final = "access_token"
_RETRY_AFTER: Final = 5


@dataclass(frozen=True, slots=True)
class HttpRequest:
    """The parts of an HTTP request the guard looks at.

    Attributes:
        method: The HTTP method.
        path: The percent-encoded path.
        query: The raw query string.
        headers: Request headers with lower-case names.
        body: The buffered body of POST, PUT and PATCH requests; None otherwise.
    """

    method: str
    path: str
    query: str
    headers: Mapping[str, str]
    body: bytes | None = None


@dataclass(frozen=True, slots=True)
class Allow:
    """Forward the request.

    Attributes:
        context: The access context; None for public requests.
        query: A rewritten query string, or None to keep the original.
        body: A rewritten body, or None to keep the original.
    """

    context: AccessContext | None
    query: str | None = None
    body: bytes | None = None


@dataclass(frozen=True, slots=True)
class Refuse:
    """Answer the request with an error (contracts/http-behaviour.md)."""

    status: int
    issue: IssueCode
    reason: ReasonCode
    challenge: str | None = None
    retry_after: int | None = None


GuardDecision = Allow | Refuse
"""What the guard decided for a request to a guarded FHIR base URL."""


@dataclass(frozen=True, slots=True)
class _Presented:
    token: str | None
    query: str | None
    body: bytes | None
    form: dict[str, str] | None


class _BadPresentation(Exception):
    pass


class Guard:
    """Decides FHIR requests for the configured FHIR base URLs (framework-free).

    Args:
        settings: The guard settings.
        validator: How bearer tokens are validated.
        operation_policy: Operations, batches, transactions, system-level interactions
            (default: refuse).
        user_access_policy: Requests allowed only by ``user/`` scopes (default: refuse).
        shared_resource_policy: Explicitly granted shared types under ``patient/`` scopes
            (default: allow).
        request_parser: Maps HTTP requests to FHIR interactions (FR-020).
        events: Receive a :class:`~fracm.guard.GuardEvent` per decision.
        clock: The time source for events.
    """

    def __init__(
        self,
        *,
        settings: GuardSettings,
        validator: TokenValidator,
        operation_policy: OperationPolicy | None = None,
        user_access_policy: UserAccessPolicy | None = None,
        shared_resource_policy: SharedResourcePolicy | None = None,
        request_parser: RequestParser = parse_fhir_request,
        events: Sequence[GuardEventListener] = (),
        clock: Clock | None = None,
    ) -> None:
        self.settings = settings
        self._validator = validator
        self._operation_policy = operation_policy or RefuseAll()
        self._user_access_policy = user_access_policy or RefuseAll()
        self._shared_resource_policy = shared_resource_policy or AllowAll()
        self._parse = request_parser
        self._events = tuple(events)
        self._clock = clock or SystemClock()

    def endpoint_for(self, path: str) -> GuardEndpoint | None:
        """Return the guarded endpoint ``path`` belongs to, or None (not guarded).

        Paths listed in the endpoint's ``excluded_paths`` are not guarded.
        """
        endpoint = self.settings.endpoint_for_path(path)
        if endpoint is None or endpoint.excludes(path):
            return None
        return endpoint

    async def decide(
        self, request: HttpRequest, *, capabilities: EnforcementCapabilities
    ) -> GuardDecision | None:
        """Decide ``request``; None when its path is not under a guarded FHIR base URL."""
        endpoint = self.endpoint_for(request.path)
        if endpoint is None:
            return None
        realm = endpoint.base_url
        try:
            presented = self._presented(request)
        except _BadPresentation:
            return await self._refuse(
                Refuse(
                    400,
                    IssueCode.INVALID,
                    ReasonCode.MALFORMED,
                    bearer_challenge(realm, error="invalid_request"),
                ),
                endpoint,
            )
        query = request.query if presented.query is None else presented.query
        try:
            fhir = self._parse(
                request.method,
                request.path,
                query,
                endpoint=endpoint,
                form=presented.form,
                body=request.body,
                headers=request.headers,
            )
        except MalformedRequest:
            return await self._refuse(
                Refuse(400, IssueCode.INVALID, ReasonCode.MALFORMED), endpoint
            )
        if fhir.public:
            return Allow(None, presented.query, presented.body)
        if presented.token is None:
            return await self._refuse(
                Refuse(401, IssueCode.LOGIN, ReasonCode.NO_TOKEN, bearer_challenge(realm)),
                endpoint,
                fhir,
            )
        try:
            token = await self._validator.validate(presented.token, audience=endpoint.base_url)
        except TokenRejected:
            challenge = bearer_challenge(realm, error="invalid_token")
            refusal = Refuse(401, IssueCode.SECURITY, ReasonCode.INVALID_TOKEN, challenge)
            return await self._refuse(refusal, endpoint, fhir)
        except AuthorizationServerUnavailable:
            refusal = Refuse(
                503, IssueCode.TRANSIENT, ReasonCode.UNAVAILABLE, retry_after=_RETRY_AFTER
            )
            return await self._refuse(refusal, endpoint, fhir)
        return await self._authorize(fhir, token, presented, endpoint, capabilities, request)

    # --- token presentation (RFC 6750 §2) ---------------------------------------------------

    def _presented(self, request: HttpRequest) -> _Presented:
        header = request.headers.get("authorization")
        scheme, _, value = (header or "").partition(" ")
        from_header = value.strip() if scheme.lower() == "bearer" else None
        pairs = parse_qsl(request.query, keep_blank_values=True)
        in_query = [v for k, v in pairs if k == _TOKEN_PARAM]
        form: dict[str, str] | None = None
        in_form: list[str] = []
        content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
        if request.method.upper() == "POST" and content_type == _FORM and request.body is not None:
            try:
                form_pairs = parse_qsl(request.body.decode("utf-8"), keep_blank_values=True)
            except UnicodeDecodeError:
                raise _BadPresentation from None
            in_form = [v for k, v in form_pairs if k == _TOKEN_PARAM]
            form = {k: v for k, v in form_pairs if k != _TOKEN_PARAM}
        sources = [
            t for t in ([from_header] if from_header is not None else []) + in_query + in_form
        ]
        if len(sources) > 1:
            raise _BadPresentation
        if (in_query and not self.settings.allow_query_token) or (
            in_form and not self.settings.allow_form_token
        ):
            raise _BadPresentation
        query = urlencode([(k, v) for k, v in pairs if k != _TOKEN_PARAM]) if in_query else None
        body = urlencode(list((form or {}).items())).encode() if in_form else None
        return _Presented(sources[0] if sources else None, query, body, form)

    # --- authorization ----------------------------------------------------------------------

    async def _authorize(
        self,
        fhir: FhirRequest,
        token: ValidatedToken,
        presented: _Presented,
        endpoint: GuardEndpoint,
        capabilities: EnforcementCapabilities,
        http: HttpRequest,
    ) -> GuardDecision:
        """Decide from scopes and policies, patient context and granular scopes (US2-US4)."""
        required: list[RequiredConstraint] = []
        params: tuple[tuple[str, str], ...] | None = None
        try:
            if fhir.interaction in _POLICY_INTERACTIONS:
                policy = await self._operation_policy.decide(fhir, token)
                if not policy.allowed:
                    raise _Refused(_policy_refusal())
                required += policy.required
            else:
                assert fhir.interaction is not None  # noqa: S101 - public requests return earlier
                assert fhir.resource_type is not None  # noqa: S101 - only system-level lacks a type
                chosen = _covering_context(token, fhir.interaction, fhir.resource_type)
                if chosen is None:
                    raise _Refused(_insufficient(endpoint, token, fhir))
                context, decision = chosen
                if context is ScopeContext.USER:
                    policy = await self._user_access_policy.decide(fhir, token)
                    if not policy.allowed:
                        raise _Refused(_policy_refusal())
                    required += policy.required
                if context is ScopeContext.PATIENT:
                    params = await self._patient(fhir, token, decision, endpoint, http, required)
                if decision.outcome is AccessOutcome.ALLOW_WITH_CONSTRAINTS:
                    params = _granular(fhir, token, decision, endpoint, params, required)
                required += _includes(fhir, token, context, endpoint)
        except _Refused as refused:
            return await self._refuse(refused.refusal, endpoint, fhir, token)
        if any(not capabilities.supports(c) for c in required):
            refusal = Refuse(403, IssueCode.FORBIDDEN, ReasonCode.UNSUPPORTED_CONSTRAINT)
            return await self._refuse(refusal, endpoint, fhir, token)
        forwarded = fhir if params is None else replace(fhir, params=params)
        access = AccessContext(
            client_id=token.client_id,
            subject=token.subject,
            fhir_user=token.fhir_user,
            patient=token.launch.patient,
            encounter=token.launch.encounter,
            fhir_context=token.launch.fhir_context,
            scopes=token.scopes,
            expires_at=token.expires_at,
            request=forwarded,
            required=tuple(dict.fromkeys(required)),
        )
        await self._emit(GuardEventType.ALLOWED, endpoint, forwarded, token, None)
        if params is None:
            return Allow(access, presented.query, presented.body)
        if presented.form is not None:  # POST _search: every parameter goes in the form body
            return Allow(access, "", urlencode(params).encode())
        return Allow(access, urlencode(params), presented.body)

    async def _patient(
        self,
        fhir: FhirRequest,
        token: ValidatedToken,
        decision: AccessDecision,
        endpoint: GuardEndpoint,
        http: HttpRequest,
        required: list[RequiredConstraint],
    ) -> tuple[tuple[str, str], ...] | None:
        """Apply the patient-context rules (FR-011 to FR-014); return narrowed parameters."""
        patient = token.launch.patient
        if patient is None:
            raise _Refused(Refuse(403, IssueCode.FORBIDDEN, ReasonCode.NO_PATIENT_CONTEXT))
        rtype = str(fhir.resource_type)
        interaction = fhir.interaction
        if rtype != "Patient" and rtype not in patient_compartment(fhir.fhir_version):
            await self._shared(fhir, token, decision, endpoint, required)
            return None
        if fhir.conditional or interaction is Interaction.HISTORY_TYPE:
            raise _Refused(_other_patient())
        params: tuple[tuple[str, str], ...] | None = None
        if interaction is Interaction.SEARCH_TYPE:
            try:
                params = narrow_patient_search(fhir, patient)
            except CannotProve:
                raise _Refused(_other_patient()) from None
        elif fhir.resource_id is not None:
            if rtype == "Patient":
                if fhir.resource_id != patient:
                    raise _Refused(_other_patient())
            else:
                required.append(PatientMembership(patient, rtype))
        if interaction in _WRITES and _write_needs_membership(fhir, http, patient):
            required.append(PatientMembership(patient, rtype))
        return params

    async def _shared(
        self,
        fhir: FhirRequest,
        token: ValidatedToken,
        decision: AccessDecision,
        endpoint: GuardEndpoint,
        required: list[RequiredConstraint],
    ) -> None:
        """Shared types under ``patient/`` scopes: explicit scopes and reads only (FR-014)."""
        if fhir.interaction not in _READS:
            raise _Refused(_other_patient())
        if not any(not s.is_wildcard for s in decision.matched):
            raise _Refused(_insufficient(endpoint, token, fhir))
        policy = await self._shared_resource_policy.decide(fhir, token)
        if not policy.allowed:
            raise _Refused(_policy_refusal())
        required += policy.required

    async def constraint_not_applied(self, context: AccessContext) -> None:
        """Report a handler that did not acknowledge a required constraint (research R9)."""
        if self._events:
            fhir = context.request
            await dispatch(
                self._events,
                GuardEvent(
                    GuardEventType.CONSTRAINT_NOT_APPLIED,
                    fhir.base_url,
                    self._clock.now(),
                    client_id=context.client_id,
                    user=context.fhir_user or context.subject,
                    interaction=None if fhir.interaction is None else fhir.interaction.value,
                    resource_type=fhir.resource_type,
                    reason=ReasonCode.CONSTRAINT_NOT_APPLIED,
                ),
            )

    # --- events -----------------------------------------------------------------------------

    async def _refuse(
        self,
        refusal: Refuse,
        endpoint: GuardEndpoint,
        fhir: FhirRequest | None = None,
        token: ValidatedToken | None = None,
    ) -> Refuse:
        kind = {
            ReasonCode.INVALID_TOKEN: GuardEventType.TOKEN_REJECTED,
            ReasonCode.UNAVAILABLE: GuardEventType.UNAVAILABLE,
        }.get(refusal.reason, GuardEventType.REFUSED)
        await self._emit(kind, endpoint, fhir, token, refusal.reason)
        return refusal

    async def _emit(
        self,
        kind: GuardEventType,
        endpoint: GuardEndpoint,
        fhir: FhirRequest | None,
        token: ValidatedToken | None,
        reason: ReasonCode | None,
    ) -> None:
        """Dispatch one event; nothing is built when no listener is registered (R12)."""
        if not self._events:
            return
        await dispatch(
            self._events,
            GuardEvent(
                kind,
                endpoint.base_url,
                self._clock.now(),
                client_id=None if token is None else token.client_id,
                user=None if token is None else _user(token),
                interaction=None
                if fhir is None or fhir.interaction is None
                else fhir.interaction.value,
                resource_type=None if fhir is None else fhir.resource_type,
                reason=reason,
            ),
        )
