"""The App State service, **experimental** (SMART App Launch v2.2.0 app-state.html; feature 006).

Framework-free: :func:`fracm.appstate.router.app_state_router` maps HTTP onto it. Every request
is authenticated (feature 005 validators), checked against the shape rules, then decided by
:func:`fracm.appstate.access.decide` from the request alone (FR-015) before the store is used.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Final
from uuid import uuid4

from fracm.appstate.access import Outcome, decide, subject_type
from fracm.appstate.events import AppStateEvent, AppStateEventType, dispatch
from fracm.appstate.model import AppStateRecord, TrustContext
from fracm.appstate.rules import (
    PRECONDITION,
    RuleError,
    check_body,
    parse_if_match,
    parse_query,
)
from fracm.appstate.trust import effective_trust
from fracm.clients.errors import ClientNotFound
from fracm.guard.errors import bearer_challenge
from fracm.guard.validation import AuthorizationServerUnavailable, TokenRejected
from fracm.scopes import Interaction
from fracm.storage.ports import SystemClock

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from datetime import datetime

    from pydantic import JsonValue

    from fracm.appstate.access import AccessResult
    from fracm.appstate.events import AppStateEventListener
    from fracm.appstate.model import StateCode, StateCodeTrust
    from fracm.appstate.rules import ParsedBody
    from fracm.appstate.store import AppStateStore
    from fracm.clients.model import Client
    from fracm.clients.service import ClientService
    from fracm.config import AppStateSettings
    from fracm.guard.validation import TokenValidator, ValidatedToken
    from fracm.storage.ports import Clock

__all__ = ["AppStateResult", "AppStateService", "CleanupReport"]

REALM: Final = "appstate"
FORBIDDEN: Final = "access to this app state is not allowed"
CAP_REACHED: Final = "the record limit for this subject is reached"
_UNAUTHORIZED: Final = "a valid access token is required"
_UNAVAILABLE: Final = "the authorization server cannot be reached"
_RETRY_AFTER: Final = "5"
_PAGE: Final = 200
_JSON_HEADERS: Final = {"Cache-Control": "no-store"}


@dataclass(frozen=True, slots=True)
class AppStateResult:
    """The outcome of one App State request, **experimental**.

    Attributes:
        status: The HTTP status.
        body: The FHIR JSON body (``Basic``, ``Bundle`` or ``OperationOutcome``), or None.
        headers: Extra response headers (``ETag``, ``Location``, ``WWW-Authenticate``, ...).
    """

    status: int
    body: Mapping[str, JsonValue] | None
    headers: Mapping[str, str] = field(default_factory=dict[str, str])


@dataclass(frozen=True, slots=True)
class CleanupReport:
    """What one :meth:`AppStateService.cleanup` run did, **experimental** (FR-016).

    Attributes:
        marked: Codes newly found trusted by no app.
        cleared: Codes trusted again (marks removed).
        deleted_codes: Codes whose records were removed after the grace period.
        deleted_records: Records removed.
    """

    marked: int = 0
    cleared: int = 0
    deleted_codes: int = 0
    deleted_records: int = 0


def _outcome(status: int, issue: str, text: str, **headers: str) -> AppStateResult:
    body: dict[str, JsonValue] = {
        "resourceType": "OperationOutcome",
        "issue": [{"severity": "error", "code": issue, "diagnostics": text}],
    }
    return AppStateResult(status, body, {**_JSON_HEADERS, **headers})


class _Refused(Exception):
    """Carries a finished error result out of nested checks."""

    def __init__(
        self, result: AppStateResult, reason: str, event: AppStateEvent | None = None
    ) -> None:
        super().__init__(reason)
        self.result = result
        self.reason = reason
        self.event = event


@dataclass(frozen=True, slots=True)
class _Caller:
    token: ValidatedToken
    trust: tuple[StateCodeTrust, ...]


@dataclass(slots=True)
class _Seen:
    """What a request has established so far, for its audit event (FR-017)."""

    caller: _Caller | None = None
    code: StateCode | None = None
    subject: str | None = None
    context: TrustContext | None = None


class AppStateService:
    """Create, search, update and delete App State, **experimental** (FR-002-FR-017).

    Args:
        settings: App State settings; ``fhir_base_urls`` must list the served FHIR bases (as
            :func:`fracm.server.smart_server` resolves them).
        store: Where records live (FR-018).
        validator: Validates bearer tokens (feature 005 validators).
        clients: The client registry, for trust (FR-012) and cleanup (FR-016).
        events: Receive one event per request outcome (FR-017).
        clock: The time source.

    Raises:
        ValueError: When ``settings.fhir_base_urls`` is empty.
    """

    def __init__(
        self,
        *,
        settings: AppStateSettings,
        store: AppStateStore,
        validator: TokenValidator,
        clients: ClientService,
        events: Sequence[AppStateEventListener] = (),
        clock: Clock | None = None,
    ) -> None:
        if not settings.fhir_base_urls:
            msg = "AppStateService needs settings.fhir_base_urls"
            raise ValueError(msg)
        self.settings = settings
        self.store = store
        self._validator = validator
        self._clients = clients
        self._events = tuple(events)
        self._clock = clock or SystemClock()

    # --- public operations ----------------------------------------------------------------

    async def create(
        self, token: str | None, body: bytes, *, bases: Sequence[str] | None = None
    ) -> AppStateResult:
        """Create a record (``POST /Basic``, app-state.html "Create").

        ``bases`` (every method): the FHIR base URLs the request was addressed to, when App
        State is mounted under them; the token must be issued for one of them.
        """
        interaction = Interaction.CREATE
        seen = _Seen()
        try:
            caller = seen.caller = await self._caller(token, interaction, bases)
            parsed = self._body(body, caller, record_id=None)
            seen.code, seen.subject = parsed.code, parsed.subject
            context = seen.context = self._decide(caller, interaction, parsed.code, parsed.subject)
            cap = (
                self.settings.max_global_records
                if parsed.subject is None
                else self.settings.max_records_per_subject
            )
            now = self._clock.now()
            record = self._record(
                uuid4().hex, 1, parsed.resource, parsed.code, parsed.subject, now, caller
            )
            if not await self.store.create_within(
                record, limit=cap, trust=caller.trust, context=context
            ):
                raise _Refused(_outcome(422, "business-rule", CAP_REACHED), "cap-reached")
        except _Refused as refused:
            return await self._refusal(refused, interaction, seen)
        await self._emit(AppStateEventType.CREATED, interaction, caller, record, context)
        headers = {
            **_JSON_HEADERS,
            "ETag": record.etag,
            "Location": f"{self._base(caller)}/Basic/{record.id}/_history/{record.version}",
        }
        return AppStateResult(201, record.resource, headers)

    async def search(
        self,
        token: str | None,
        query: Sequence[tuple[str, str]],
        *,
        bases: Sequence[str] | None = None,
    ) -> AppStateResult:
        """Search by code and subject (``GET /Basic?code=&subject=``, app-state.html "Query")."""
        interaction = Interaction.SEARCH_TYPE
        seen = _Seen()
        try:
            caller = seen.caller = await self._caller(token, interaction, bases)
            try:
                code, subject = parse_query(
                    query,
                    base=caller.token.audience,
                    subject_types=self.settings.subject_types,
                )
            except RuleError as error:
                raise _Refused(_outcome(error.status, error.issue, error.text), "invalid") from None
            seen.code, seen.subject = code, subject
            context = self._decide(caller, interaction, code, subject)
            records = await self.store.search(code, subject, fhir_base=caller.token.audience)
        except _Refused as refused:
            return await self._refusal(refused, interaction, seen)
        await self._emit(
            AppStateEventType.SEARCHED, interaction, caller, None, context, code, subject
        )
        base = self._base(caller)
        bundle: dict[str, JsonValue] = {
            "resourceType": "Bundle",
            "type": "searchset",
            "total": len(records),
            "entry": [
                {
                    "fullUrl": f"{base}/Basic/{r.id}",
                    "resource": dict(r.resource),
                    "search": {"mode": "match"},
                }
                for r in records
            ],
        }
        return AppStateResult(200, bundle, dict(_JSON_HEADERS))

    async def update(
        self,
        token: str | None,
        record_id: str,
        body: bytes,
        if_match: str | None,
        *,
        bases: Sequence[str] | None = None,
    ) -> AppStateResult:
        """Replace a record (``PUT /Basic/[id]`` with ``If-Match``, app-state.html "Update")."""
        interaction = Interaction.UPDATE
        seen = _Seen()
        try:
            caller = seen.caller = await self._caller(token, interaction, bases)
            parsed = self._body(body, caller, record_id=record_id)
            seen.code, seen.subject = parsed.code, parsed.subject
            context = seen.context = self._decide(caller, interaction, parsed.code, parsed.subject)
            expected = parse_if_match(if_match)
            stored = await self.store.get(record_id)
            if (
                expected is None
                or stored is None
                or stored.code != parsed.code
                or stored.subject != parsed.subject
                or not _same_endpoint(stored, caller)
                or stored.version != expected
            ):
                raise _precondition()
            record = self._record(
                record_id,
                expected + 1,
                parsed.resource,
                parsed.code,
                parsed.subject,
                self._clock.now(),
                caller,
            )
            if not await self.store.update(record, expected_version=expected):
                raise _precondition()
        except _Refused as refused:
            return await self._refusal(refused, interaction, seen)
        await self._emit(AppStateEventType.UPDATED, interaction, caller, record, context)
        return AppStateResult(200, record.resource, {**_JSON_HEADERS, "ETag": record.etag})

    async def delete(
        self,
        token: str | None,
        record_id: str,
        if_match: str | None,
        *,
        bases: Sequence[str] | None = None,
    ) -> AppStateResult:
        """Delete a record (``DELETE /Basic/[id]`` with ``If-Match``, app-state.html "Delete").

        A missing, deleted or unreachable record and a stale version are all 412, so ids reveal
        nothing (FR-015).
        """
        interaction = Interaction.DELETE
        seen = _Seen()
        try:
            caller = seen.caller = await self._caller(token, interaction, bases)
            expected = parse_if_match(if_match)
            stored = await self.store.get(record_id) if expected is not None else None
            if expected is None or stored is None or not _same_endpoint(stored, caller):
                raise _precondition()
            seen.code, seen.subject = stored.code, stored.subject
            access = decide(
                caller.token,
                interaction=interaction,
                code=stored.code,
                subject=stored.subject,
                trust=caller.trust,
            )
            if access.outcome is Outcome.UNREACHABLE:
                raise _precondition()
            context = seen.context = self._allowed(
                access, stored.code, stored.subject, caller, interaction
            )
            if stored.version != expected or not await self.store.delete(
                record_id, expected_version=expected
            ):
                raise _precondition()
        except _Refused as refused:
            return await self._refusal(refused, interaction, seen)
        await self._emit(AppStateEventType.DELETED, interaction, caller, stored, context)
        return AppStateResult(204, None, dict(_JSON_HEADERS))

    async def cleanup(self) -> CleanupReport:
        """Apply the retention rule once, **experimental** (FR-016, research R9).

        Codes no registered app is trusted with are marked; their records are deleted once the
        mark is older than ``retention_grace``; marks of codes trusted again are removed.
        Schedule it at least daily: the grace period starts at the first run after trust ended.
        """
        now = self._clock.now()
        trust = [t for client in await self._all_clients() for t in effective_trust(client)]
        stored = await self.store.codes()
        orphans = dict(await self.store.orphans())
        report = CleanupReport()
        for code in stored:
            trusted = any(t.matches(code, c) for t in trust for c in TrustContext)
            since = orphans.pop(code, None)
            if trusted:
                if since is not None:
                    await self.store.clear_orphan(code)
                    report = _bump(report, cleared=1)
                continue
            if since is None:
                await self.store.mark_orphan(code, now)
                report = _bump(report, marked=1)
                since = now
            if now - since >= self.settings.retention_grace:
                deleted = await self.store.delete_code(code)
                await self.store.clear_orphan(code)
                report = _bump(report, deleted_codes=1, deleted_records=deleted)
        for code in orphans:  # marks of codes no longer stored
            await self.store.clear_orphan(code)
        return report

    # --- helpers ---------------------------------------------------------------------------

    async def _all_clients(self) -> list[Client]:
        found: list[Client] = []
        cursor: str | None = None
        while True:
            page = await self._clients.list(limit=_PAGE, cursor=cursor)
            found.extend(page.items)
            if page.next_cursor is None:
                return found
            cursor = page.next_cursor

    async def _caller(
        self, token: str | None, interaction: Interaction, bases: Sequence[str] | None
    ) -> _Caller:
        if not token:
            raise _Refused(
                _outcome(
                    401,
                    "login",
                    _UNAUTHORIZED,
                    **{"WWW-Authenticate": bearer_challenge(REALM)},
                ),
                "no-token",
                self._event(AppStateEventType.REFUSED, interaction, reason="no-token"),
            )
        audiences = self._audiences(bases)
        try:
            if not audiences:
                raise TokenRejected("no accepted audience")
            validated = await self._validator.validate(token, audiences=audiences)
        except TokenRejected:
            challenge = bearer_challenge(REALM, error="invalid_token")
            raise _Refused(
                _outcome(401, "login", _UNAUTHORIZED, **{"WWW-Authenticate": challenge}),
                "invalid-token",
                self._event(AppStateEventType.REFUSED, interaction, reason="invalid-token"),
            ) from None
        except AuthorizationServerUnavailable:
            raise _Refused(
                _outcome(503, "transient", _UNAVAILABLE, **{"Retry-After": _RETRY_AFTER}),
                "unavailable",
                self._event(AppStateEventType.REFUSED, interaction, reason="unavailable"),
            ) from None
        try:
            client = await self._clients.get(validated.client_id)
        except ClientNotFound:
            trust: tuple[StateCodeTrust, ...] = ()
        else:
            trust = effective_trust(client)
        return _Caller(validated, trust)

    def _audiences(self, bases: Sequence[str] | None) -> tuple[str, ...]:
        """Return the accepted token audiences.

        These are the addressed FHIR bases when App State is mounted under them, else every
        served base (App State has its own address).
        """
        served = self.settings.fhir_base_urls
        if bases is None or self.settings.url is not None:
            return served
        return tuple(b for b in served if b in set(bases))

    def _body(self, body: bytes, caller: _Caller, *, record_id: str | None) -> ParsedBody:
        try:
            return check_body(
                body,
                record_id=record_id,
                base=caller.token.audience,
                max_bytes=self.settings.max_body_bytes,
                subject_types=self.settings.subject_types,
                extension_value_types=self.settings.extension_value_types,
            )
        except RuleError as error:
            reason = "precondition" if error.status == 412 else "invalid"
            raise _Refused(
                _outcome(error.status, error.issue, error.text),
                reason,
                self._event(
                    AppStateEventType.REFUSED,
                    Interaction.UPDATE if record_id else Interaction.CREATE,
                    caller,
                    reason=reason,
                ),
            ) from None

    def _decide(
        self,
        caller: _Caller,
        interaction: Interaction,
        code: StateCode,
        subject: str | None,
    ) -> TrustContext:
        access = decide(
            caller.token, interaction=interaction, code=code, subject=subject, trust=caller.trust
        )
        return self._allowed(access, code, subject, caller, interaction)

    def _allowed(
        self,
        access: AccessResult,
        code: StateCode,
        subject: str | None,
        caller: _Caller,
        interaction: Interaction,
    ) -> TrustContext:
        if access.outcome is Outcome.ALLOWED:
            assert access.context is not None  # noqa: S101 - allowed implies a context
            return access.context
        if access.outcome is Outcome.UNREACHABLE:
            result = _outcome(403, "forbidden", FORBIDDEN)
            reason = "forbidden"
        else:
            challenge = bearer_challenge(
                REALM, error="insufficient_scope", scope=access.needed_scope
            )
            result = _outcome(403, "forbidden", FORBIDDEN, **{"WWW-Authenticate": challenge})
            reason = "insufficient-scope"
        event = self._event(
            AppStateEventType.REFUSED,
            interaction,
            caller,
            code=code,
            subject=subject,
            context=access.context,
            reason=reason,
        )
        raise _Refused(result, reason, event)

    def _base(self, caller: _Caller) -> str:
        return (self.settings.url or caller.token.audience).rstrip("/")

    @staticmethod
    def _record(
        record_id: str,
        version: int,
        resource: Mapping[str, JsonValue],
        code: StateCode,
        subject: str | None,
        now: datetime,
        caller: _Caller,
    ) -> AppStateRecord:
        stored: dict[str, JsonValue] = dict(resource)
        meta = resource.get("meta")
        stored_meta: dict[str, JsonValue] = dict(meta) if isinstance(meta, dict) else {}
        stored_meta["versionId"] = str(version)
        stored_meta["lastUpdated"] = now.isoformat().replace("+00:00", "Z")
        stored["id"] = record_id
        stored["meta"] = stored_meta
        return AppStateRecord(record_id, version, code, subject, stored, now, caller.token.audience)

    def _event(
        self,
        kind: AppStateEventType,
        interaction: Interaction,
        caller: _Caller | None = None,
        *,
        code: StateCode | None = None,
        subject: str | None = None,
        context: TrustContext | None = None,
        reason: str | None = None,
    ) -> AppStateEvent:
        token = caller.token if caller is not None else None
        return AppStateEvent(
            type=kind,
            occurred_at=self._clock.now(),
            interaction=_INTERACTION_NAMES[interaction],
            client_id=token.client_id if token else None,
            user=token.subject if token else None,
            code=str(code) if code is not None else None,
            subject_type=subject_type(subject),
            context=context.value if context is not None else None,
            reason=reason,
        )

    async def _emit(
        self,
        kind: AppStateEventType,
        interaction: Interaction,
        caller: _Caller,
        record: AppStateRecord | None,
        context: TrustContext,
        code: StateCode | None = None,
        subject: str | None = None,
    ) -> None:
        if not self._events:
            return
        event = self._event(
            kind,
            interaction,
            caller,
            code=record.code if record is not None else code,
            subject=record.subject if record is not None else subject,
            context=context,
        )
        await dispatch(self._events, event)

    async def _refusal(
        self, refused: _Refused, interaction: Interaction, seen: _Seen
    ) -> AppStateResult:
        """Dispatch the refusal's event (built from what the request established) and answer."""
        if self._events:
            event = refused.event or self._event(
                AppStateEventType.REFUSED,
                interaction,
                seen.caller,
                code=seen.code,
                subject=seen.subject,
                context=seen.context,
                reason=refused.reason,
            )
            await dispatch(self._events, event)
        return refused.result


_INTERACTION_NAMES: Final = {
    Interaction.CREATE: "create",
    Interaction.SEARCH_TYPE: "search",
    Interaction.UPDATE: "update",
    Interaction.DELETE: "delete",
}


def _same_endpoint(stored: AppStateRecord, caller: _Caller) -> bool:
    """Return whether ``stored`` is reachable through the caller's FHIR base.

    Global records belong to the base they were created through; subject records are already
    bound to it by their absolute subject.
    """
    return stored.subject is not None or stored.fhir_base == caller.token.audience


def _precondition() -> _Refused:
    return _Refused(_outcome(412, "conflict", PRECONDITION), "precondition")


def _bump(report: CleanupReport, **delta: int) -> CleanupReport:
    values = {
        "marked": report.marked,
        "cleared": report.cleared,
        "deleted_codes": report.deleted_codes,
        "deleted_records": report.deleted_records,
    }
    for key, value in delta.items():
        values[key] += value
    return CleanupReport(**values)
