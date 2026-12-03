"""The authorization flow (research R10), framework-free.

:class:`AuthorizationService` validates ``/authorize`` requests, signs users in through the
:class:`~fracm.authz.hooks.UserAuthenticator`, consumes EHR launches, negotiates scopes,
establishes the patient and encounter, applies consent, and issues and redeems codes. Every
method returns an :data:`~fracm.authz.steps.AuthorizationStep` (or a view for a UI page); the
routers in :mod:`fracm.ui` turn those into HTTP.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from fracm.authz.codes import CodeStore
from fracm.authz.consent import ConsentService, DefaultConsentPolicy
from fracm.authz.errors import AuthorizationError, TokenEndpointError
from fracm.authz.events import AuthorizationEvent, AuthorizationEventType, dispatch
from fracm.authz.hooks import (
    ConsentOutcome,
    IdentityScopePolicy,
    LoginFailure,
    SameUserLaunchAuthorizer,
)
from fracm.authz.launches import LaunchError, LaunchService
from fracm.authz.pkce import verify_pkce
from fracm.authz.request import AuthorizationRequest, parse_authorization_request
from fracm.authz.sessions import SessionManager, cookie_names
from fracm.authz.steps import (
    ConsentView,
    CookieUpdate,
    ErrorPage,
    Interact,
    LoginView,
    PatientView,
    Redirect,
)
from fracm.authz.transactions import TransactionStore, new_browser_secret
from fracm.clients.errors import ClientUnavailable
from fracm.config import ConfigurationError
from fracm.context import LaunchContext
from fracm.i18n import N_
from fracm.scopes import (
    IdentityScopeName,
    InvalidScopeError,
    NegotiationOptions,
    NegotiationPolicy,
    ScopeSet,
    negotiate,
    parse_scopes,
)
from fracm.storage.ports import SystemClock
from fracm.tokens.model import STORED_SCOPES, GrantContext, RedeemedCode

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping, Sequence

    from pydantic import JsonValue

    from fracm.authz.events import AuthorizationEventListener
    from fracm.authz.hooks import (
        AuthenticatedUser,
        ConsentPolicy,
        LaunchAuthorizer,
        ScopePolicy,
        UserAuthenticator,
        UserDirectory,
    )
    from fracm.authz.request_context import RequestContext
    from fracm.authz.steps import AuthorizationStep
    from fracm.clients.model import Client
    from fracm.clients.service import ClientService
    from fracm.config import AuthorizationServerSettings, FhirEndpointSettings
    from fracm.storage.ports import Clock, SessionProvider
    from fracm.storage.records import AuthSession, TransactionRecord
    from fracm.tokens import TokenService

__all__ = ["AuthorizationService"]

_EXPIRED = N_("This sign-in has expired or was opened in another browser. Please start again.")


@dataclass(frozen=True, slots=True)
class _Flow:
    tx: TransactionRecord
    request: AuthorizationRequest
    client: Client
    endpoint: FhirEndpointSettings

    @property
    def tx_id(self) -> str:
        return str(self.tx.id)


def _with_query(url: str, params: Mapping[str, str | None]) -> str:
    parts = urlsplit(url)
    query = parse_qsl(parts.query, keep_blank_values=True)
    query += [(k, v) for k, v in params.items() if v is not None]
    return urlunsplit(parts._replace(query=urlencode(query)))


def _add_cookies(step: AuthorizationStep, cookies: Sequence[CookieUpdate]) -> AuthorizationStep:
    if not cookies:
        return step
    return replace(step, cookies=(*cookies, *step.cookies))


class AuthorizationService:
    """Runs the SMART authorization code flow.

    Args:
        settings: The server settings (``issuer`` is required).
        clients: The client registry.
        sessions: The storage.
        tokens: Used to revoke tokens when a code is replayed.
        authenticator: Signs users in.
        directory: Resolves ``fhirUser``, patients and encounters.
        consent: The consent policy. Defaults to :class:`DefaultConsentPolicy`.
        scope_policy: Narrows what users may grant. Defaults to no narrowing.
        launch_authorizer: Decides whether a user may use an EHR launch.
        negotiation_policy: ``STRICT`` rejects requests with unknown or disallowed scopes
            (``invalid_scope``); ``LENIENT`` (default) drops them.
        events: Audit event listeners.
        clock: The time source.
    """

    def __init__(
        self,
        *,
        settings: AuthorizationServerSettings,
        clients: ClientService,
        sessions: SessionProvider,
        tokens: TokenService,
        authenticator: UserAuthenticator,
        directory: UserDirectory,
        consent: ConsentPolicy | None = None,
        scope_policy: ScopePolicy | None = None,
        launch_authorizer: LaunchAuthorizer | None = None,
        negotiation_policy: NegotiationPolicy = NegotiationPolicy.LENIENT,
        events: Sequence[AuthorizationEventListener] = (),
        clock: Clock | None = None,
    ) -> None:
        if settings.issuer is None:
            msg = "AuthorizationService requires AuthorizationServerSettings.issuer"
            raise ConfigurationError((msg,))
        self.settings = settings
        self.issuer = settings.issuer
        self.clients = clients
        self.cookies = cookie_names(settings)
        self._storage = sessions
        self._tokens = tokens
        self._authenticator = authenticator
        self._directory = directory
        self._consent_policy = consent or DefaultConsentPolicy()
        self._scope_policy = scope_policy or IdentityScopePolicy()
        self._launches = launch_authorizer or SameUserLaunchAuthorizer()
        self._negotiation_policy = negotiation_policy
        self._events = tuple(events)
        self.clock = clock or SystemClock()
        self.sessions = SessionManager(settings=settings, sessions=sessions, clock=self.clock)
        self.transactions = TransactionStore(settings=settings, sessions=sessions, clock=self.clock)
        self.codes = CodeStore(settings=settings, sessions=sessions, clock=self.clock)
        self.consents = ConsentService(settings=settings, sessions=sessions, clock=self.clock)
        self.launches = LaunchService(
            settings=settings, sessions=sessions, clients=clients, clock=self.clock
        )

    # --- the authorization endpoint ----------------------------------------------------------

    async def start(
        self,
        params: Sequence[tuple[str, str]],
        *,
        request: RequestContext,
        body_size: int = 0,
    ) -> AuthorizationStep:
        """Handle ``GET`` or ``POST /authorize``."""
        try:
            parsed, client = await parse_authorization_request(
                params, settings=self.settings, clients=self.clients, body_size=body_size
            )
        except AuthorizationError as error:
            return self._from_error(error)
        browser = request.cookie(self.cookies.browser)
        cookies: tuple[CookieUpdate, ...] = ()
        if browser is None:
            browser = new_browser_secret()
            cookies = (CookieUpdate(self.cookies.browser, browser),)
        tx = await self.transactions.create(parsed, browser)
        endpoint = self.settings.endpoint_for(parsed.aud)
        assert endpoint is not None  # noqa: S101 - validated by the parser
        flow = _Flow(tx, parsed, client, endpoint)
        await self._emit(AuthorizationEventType.STARTED, flow, None, {"aud": parsed.aud})
        return _add_cookies(await self._after_start(flow, request), cookies)

    async def _after_start(self, flow: _Flow, request: RequestContext) -> AuthorizationStep:
        session = await self.sessions.resolve(request.cookie(self.cookies.session))
        user = await self._session_user(session)
        prompt = flow.request.prompt
        needs_login = (
            session is None
            or user is None
            or "login" in prompt
            or self.sessions.too_old(session, flow.request.max_age, self.clock.now())
        )
        if "none" in prompt and needs_login:
            return await self._fail(flow, "login_required", "the user is not signed in")
        if needs_login or "select_account" in prompt:
            return Interact("login", flow.tx_id)
        assert session is not None  # noqa: S101
        assert user is not None  # noqa: S101
        return await self._authenticated(flow, session, user)

    # --- UI steps ----------------------------------------------------------------------------

    async def login_view(
        self, tx: str, *, request: RequestContext, error: str | None = None
    ) -> LoginView | ErrorPage:
        """Return the sign-in page of a transaction."""
        flow = await self._load(tx, request, "pending")
        if isinstance(flow, ErrorPage):
            return flow
        current = None
        if "select_account" in flow.request.prompt:
            current = await self._session_user(
                await self.sessions.resolve(request.cookie(self.cookies.session))
            )
        fields = self._authenticator.login_form_fields(
            login_hint=flow.request.login_hint, current_user=current
        )
        return LoginView(
            flow.tx_id, flow.client, tuple(fields), current, error, flow.request.ui_locales
        )

    async def submit_login(
        self, tx: str, form: Mapping[str, str], *, request: RequestContext
    ) -> AuthorizationStep | LoginView:
        """Handle the sign-in form (or the "continue as" choice of ``select_account``)."""
        flow = await self._load(tx, request, "pending")
        if isinstance(flow, ErrorPage):
            return flow
        current = await self.sessions.resolve(request.cookie(self.cookies.session))
        if form.get("account") == "continue":
            user = await self._session_user(current)
            if current is None or user is None:
                return await self._login_again(flow, request)
            return await self._authenticated(flow, current, user)
        result = await self._authenticator.authenticate(form, request=request)
        if isinstance(result, LoginFailure):
            view = await self.login_view(tx, request=request, error=result.message)
            assert isinstance(view, LoginView)  # noqa: S101 - the transaction was just loaded
            return view
        cookies: list[CookieUpdate] = []
        if current is not None:
            await self.end_session(current)
        secret, session = await self.sessions.create(result)
        cookies.append(CookieUpdate(self.cookies.session, secret))
        return _add_cookies(await self._authenticated(flow, session, result), cookies)

    async def _login_again(self, flow: _Flow, request: RequestContext) -> LoginView:
        view = await self.login_view(
            flow.tx_id, request=request, error=N_("Your session has ended. Please sign in.")
        )
        assert isinstance(view, LoginView)  # noqa: S101
        return view

    async def patient_view(
        self, tx: str, query: str | None, *, request: RequestContext, error: str | None = None
    ) -> PatientView | ErrorPage:
        """Return the patient picker of a transaction."""
        loaded = await self._load_signed_in(tx, request, "authenticated")
        if isinstance(loaded, ErrorPage):
            return loaded
        flow, _, user = loaded
        patients = await self._directory.search_patients(user, query, aud=flow.request.aud)
        return PatientView(
            flow.tx_id, flow.client, tuple(patients), query, error, flow.request.ui_locales
        )

    async def select_patient(
        self, tx: str, patient_id: str, *, request: RequestContext
    ) -> AuthorizationStep | PatientView:
        """Handle the patient picker."""
        loaded = await self._load_signed_in(tx, request, "authenticated")
        if isinstance(loaded, ErrorPage):
            return loaded
        flow, session, user = loaded
        aud = flow.request.aud
        if not patient_id or not await self._directory.can_access_patient(
            user, patient_id, aud=aud
        ):
            view = await self.patient_view(
                tx, None, request=request, error=N_("Choose a patient from the list.")
            )
            assert isinstance(view, PatientView)  # noqa: S101
            return view
        launch = GrantContext.from_json(flow.tx.context or {}).launch.with_patient(patient_id)
        return await self._context_ready(flow, session, user, launch)

    async def consent_view(self, tx: str, *, request: RequestContext) -> ConsentView | ErrorPage:
        """Return the consent page of a transaction."""
        loaded = await self._load_signed_in(tx, request, "context-ready")
        if isinstance(loaded, ErrorPage):
            return loaded
        flow, _, user = loaded
        granted = self._granted(flow)
        context = GrantContext.from_json(flow.tx.context or {})
        return ConsentView(
            flow.tx_id,
            flow.client,
            user,
            granted,
            patient_id=context.launch.patient,
            no_data_access=len(granted) == 0,
            ui_locales=flow.request.ui_locales,
        )

    async def submit_consent(
        self,
        tx: str,
        *,
        approve: bool,
        approved: Collection[str] | None = None,
        request: RequestContext,
    ) -> AuthorizationStep:
        """Handle the consent form. ``approved`` narrows the grant to the checked scopes."""
        loaded = await self._load_signed_in(tx, request, "context-ready")
        if isinstance(loaded, ErrorPage):
            return loaded
        flow, session, user = loaded
        if not approve:
            await self._emit(AuthorizationEventType.CONSENT_DENIED, flow, user.id)
            return await self._fail(flow, "access_denied", "the user denied the request")
        scopes = self._granted(flow)
        if approved is not None:
            chosen = parse_scopes(" ".join(approved), options=STORED_SCOPES)
            scopes = negotiate(scopes, allowed=scopes, consent=chosen).granted
        await self.consents.remember(user.id, flow.client.client_id, scopes)
        await self._emit(
            AuthorizationEventType.CONSENT_GIVEN, flow, user.id, {"scope": len(scopes)}
        )
        return await self._issue(flow, session, user, scopes)

    async def logout(self, *, request: RequestContext) -> tuple[CookieUpdate, ...]:
        """End the current session; return the cookie changes."""
        session = await self.sessions.resolve(request.cookie(self.cookies.session))
        if session is not None:
            await self.end_session(session)
        return (CookieUpdate(self.cookies.session, None),)

    async def end_session(self, session: AuthSession) -> None:
        """End a session and revoke the online refresh tokens bound to it."""
        await self.sessions.end(session.id)
        await self._tokens.end_session(session.id)

    # --- the flow ----------------------------------------------------------------------------

    async def _authenticated(
        self, flow: _Flow, session: AuthSession, user: AuthenticatedUser
    ) -> AuthorizationStep:
        launch = LaunchContext()
        if flow.request.launch is not None:
            consumed = await self._consume_launch(flow, user, flow.request.launch)
            if not isinstance(consumed, LaunchContext):
                return consumed
            launch = consumed
        try:
            result = negotiate(
                flow.request.scope,
                allowed=flow.client.allowed_scopes,
                supported=flow.endpoint.scopes_supported,
                options=NegotiationOptions(
                    policy=self._negotiation_policy, fhir_version=flow.endpoint.fhir_version
                ),
            )
        except InvalidScopeError:
            return await self._fail(flow, "invalid_scope", "a requested scope is not allowed")
        limit = await self._scope_policy.allowed(
            user=user, client=flow.client, requested=result.granted
        )
        if limit is not result.granted:
            result = negotiate(result.granted, allowed=limit)
        tx = await self.transactions.save(
            flow.tx,
            status="authenticated",
            user_id=user.id,
            session_id=session.id,
            granted_scopes=result.scope_string,
            context=GrantContext(launch).to_json(),
        )
        return await self._establish(replace(flow, tx=tx), session, user)

    async def _consume_launch(
        self, flow: _Flow, user: AuthenticatedUser, value: str
    ) -> LaunchContext | AuthorizationStep:
        try:
            return await self.launches.consume(
                value, client_id=flow.client.client_id, user=user, authorizer=self._launches
            )
        except LaunchError as error:
            return await self._fail(flow, error.error, error.description)

    async def _establish(
        self, flow: _Flow, session: AuthSession, user: AuthenticatedUser
    ) -> AuthorizationStep:
        granted = self._granted(flow)
        needs = negotiate(granted, allowed=granted).requirements
        launch = GrantContext.from_json(flow.tx.context or {}).launch
        if needs.patient and launch.patient is None:
            if user.is_patient_of is not None:
                launch = launch.with_patient(user.is_patient_of)
            else:
                patients = await self._directory.search_patients(user, None, aud=flow.request.aud)
                if len(patients) == 1:
                    launch = launch.with_patient(patients[0].id)
                elif not patients:
                    return await self._fail(
                        flow, "access_denied", "no patient is available to this user"
                    )
                elif "none" in flow.request.prompt:
                    return await self._fail(
                        flow, "interaction_required", "a patient must be selected"
                    )
                else:
                    return Interact("patient", flow.tx_id)
        return await self._context_ready(flow, session, user, launch)

    async def _context_ready(
        self, flow: _Flow, session: AuthSession, user: AuthenticatedUser, launch: LaunchContext
    ) -> AuthorizationStep:
        granted = self._granted(flow)
        aud = flow.request.aud
        needs = negotiate(granted, allowed=granted).requirements
        if needs.encounter and launch.encounter is None and launch.patient is not None:
            encounters = await self._directory.encounters(user, launch.patient, aud=aud)
            if len(encounters) == 1:
                launch = launch.model_copy(update={"encounter": encounters[0].id})
        fhir_user = None
        if granted.has_identity(IdentityScopeName.FHIR_USER):
            fhir_user = user.fhir_user or await self._directory.fhir_user(user, aud=aud)
        tx = await self.transactions.save(
            flow.tx, status="context-ready", context=GrantContext(launch, fhir_user).to_json()
        )
        return await self._consent(replace(flow, tx=tx), session, user)

    async def _consent(
        self, flow: _Flow, session: AuthSession, user: AuthenticatedUser
    ) -> AuthorizationStep:
        granted = self._granted(flow)
        remembered = await self.consents.remembered(user.id, flow.client.client_id)
        decision = await self._consent_policy.decide(
            user=user, client=flow.client, scopes=granted, remembered=remembered
        )
        if decision.outcome is ConsentOutcome.DENY:
            await self._emit(AuthorizationEventType.CONSENT_DENIED, flow, user.id)
            return await self._fail(flow, "access_denied", "the request is not permitted")
        ask = (
            decision.outcome is ConsentOutcome.ASK
            or len(granted) == 0
            or "consent" in flow.request.prompt
        )
        if not ask:
            scopes = granted
            if decision.scope_override is not None:
                scopes = negotiate(
                    granted, allowed=granted, consent=decision.scope_override
                ).granted
            return await self._issue(flow, session, user, scopes)
        if "none" in flow.request.prompt:
            return await self._fail(flow, "consent_required", "the user must approve the request")
        return Interact("consent", flow.tx_id)

    async def _issue(
        self, flow: _Flow, session: AuthSession, user: AuthenticatedUser, scopes: ScopeSet
    ) -> AuthorizationStep:
        context = GrantContext.from_json(flow.tx.context or {})
        code, code_id = await self.codes.issue(
            flow.request, session=session, scopes=scopes, context=context
        )
        await self.transactions.finish(flow.tx)
        await self._emit(
            AuthorizationEventType.CODE_ISSUED, flow, user.id, {"code_id": str(code_id)}
        )
        return Redirect(
            _with_query(
                flow.request.redirect_uri,
                {"code": code, "state": flow.request.state, "iss": self.issuer},
            )
        )

    # --- the token endpoint ------------------------------------------------------------------

    async def redeem_code(
        self, code: str, *, client: Client, redirect_uri: str, code_verifier: str
    ) -> RedeemedCode:
        """Redeem a code for ``client`` (FR-013, FR-016).

        Raises:
            TokenEndpointError: ``invalid_grant`` for unknown, expired, replayed or mismatched
                codes. A replay revokes every token issued from the code.
        """
        result = await self.codes.redeem(code)
        record = result.record
        if result.status == "not-found" or record is None:
            raise TokenEndpointError("invalid_grant", "the code is invalid or expired")
        if result.status == "replay":
            revoked = await self._tokens.revoke_for_code(record.id)
            await self._emit_raw(
                AuthorizationEventType.CODE_REPLAYED,
                record.client_id,
                record.user_id,
                {"code_id": str(record.id), "revoked": revoked},
            )
            raise TokenEndpointError("invalid_grant", "the code was already used")
        if record.client_id != client.client_id:
            raise TokenEndpointError("invalid_grant", "the code was issued to another client")
        if record.redirect_uri != redirect_uri:
            raise TokenEndpointError("invalid_grant", "redirect_uri does not match")
        if not verify_pkce(code_verifier, record.code_challenge):
            raise TokenEndpointError("invalid_grant", "code_verifier does not match")
        await self._emit_raw(
            AuthorizationEventType.CODE_EXCHANGED,
            record.client_id,
            record.user_id,
            {"code_id": str(record.id)},
        )
        return RedeemedCode.from_record(record)

    # --- helpers -----------------------------------------------------------------------------

    def _granted(self, flow: _Flow) -> ScopeSet:
        return parse_scopes(flow.tx.granted_scopes or "", options=STORED_SCOPES)

    async def _session_user(self, session: AuthSession | None) -> AuthenticatedUser | None:
        if session is None:
            return None
        user = await self._authenticator.lookup(session.user_id)
        if user is None:
            return None
        return replace(user, auth_time=session.auth_time, amr=session.amr)

    async def _load(self, tx: str, request: RequestContext, status: str) -> _Flow | ErrorPage:
        record = await self.transactions.load(tx, request.cookie(self.cookies.browser))
        if record is None or record.status != status:
            return ErrorPage("invalid_request", "unknown or expired transaction", message=_EXPIRED)
        parsed = AuthorizationRequest.from_json(record.request)
        endpoint = self.settings.endpoint_for(parsed.aud)
        try:
            client = await self.clients.get_active(record.client_id)
        except ClientUnavailable:
            client = None
        if client is None or endpoint is None:
            await self.transactions.finish(record)
            return ErrorPage(
                "invalid_request",
                "the client or FHIR server is no longer available",
                message=N_("The application is no longer available."),
            )
        return _Flow(record, parsed, client, endpoint)

    async def _load_signed_in(
        self, tx: str, request: RequestContext, status: str
    ) -> tuple[_Flow, AuthSession, AuthenticatedUser] | ErrorPage:
        flow = await self._load(tx, request, status)
        if isinstance(flow, ErrorPage):
            return flow
        session = await self.sessions.resolve(request.cookie(self.cookies.session))
        user = await self._session_user(session)
        if session is None or user is None or session.id != flow.tx.session_id:
            return ErrorPage("invalid_request", "unknown or expired transaction", message=_EXPIRED)
        return flow, session, user

    def _from_error(self, error: AuthorizationError) -> AuthorizationStep:
        if error.redirectable and error.redirect_uri is not None:
            return Redirect(
                _with_query(
                    error.redirect_uri,
                    {
                        "error": error.error,
                        "error_description": error.description,
                        "state": error.state,
                        "iss": self.issuer,
                    },
                )
            )
        return ErrorPage(error.error, error.description, error.status)

    async def _fail(self, flow: _Flow, error: str, description: str) -> AuthorizationStep:
        await self.transactions.finish(flow.tx)
        return self._from_error(
            AuthorizationError(
                error,
                description,
                redirectable=True,
                redirect_uri=flow.request.redirect_uri,
                state=flow.request.state,
            )
        )

    async def _emit(
        self,
        kind: AuthorizationEventType,
        flow: _Flow,
        user_id: str | None,
        details: Mapping[str, JsonValue] | None = None,
    ) -> None:
        await self._emit_raw(kind, flow.client.client_id, user_id, details)

    async def _emit_raw(
        self,
        kind: AuthorizationEventType,
        client_id: str,
        user_id: str | None,
        details: Mapping[str, JsonValue] | None = None,
    ) -> None:
        event = AuthorizationEvent(kind, client_id, self.clock.now(), user_id, dict(details or {}))
        await dispatch(self._events, event)
