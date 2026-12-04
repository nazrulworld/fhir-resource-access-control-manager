"""The authorization endpoint and the default UI steps (contracts/http-api.md).

``GET|POST {prefix}`` is the authorization endpoint. ``{prefix}/login``, ``/patient``,
``/consent`` and ``/logout`` are the UI steps; ``{prefix}/static/*`` serves the stylesheets.
Every HTML response carries the security headers of research R6, and every form is
CSRF-protected with a token bound to the transaction and the browser.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from fracm.authz import (
    ConsentView,
    ErrorPage,
    LoginView,
    PatientView,
    Redirect,
    RequestContext,
)
from fracm.authz.request import MAX_BODY_BYTES
from fracm.i18n import N_
from fracm.ui.csrf import csrf_token, verify_csrf
from fracm.ui.headers import origin_of, security_headers
from fracm.ui.locale import negotiate_locale

if TYPE_CHECKING:
    from collections.abc import Iterable

    from fracm.authz import AuthorizationService, AuthorizationStep, CookieUpdate
    from fracm.ui.environment import UiState

__all__ = ["ui_router"]

_LOGIN: Final = "login"
_PATIENT: Final = "patient"
_CONSENT: Final = "consent"
_LOGOUT: Final = "logout"
_CSRF_FAILED: Final = N_("The form has expired. Please go back to the application and try again.")
_UNAVAILABLE: Final = N_("The sign-in service is starting. Please try again shortly.")


def _context(request: Request, form: dict[str, str] | None = None) -> RequestContext:
    return RequestContext(
        base_url=str(request.base_url).rstrip("/"),
        cookies=dict(request.cookies),
        headers=dict(request.headers),
        remote_addr=request.client.host if request.client else None,
        form=form or {},
    )


def _single_form(body: bytes) -> tuple[list[tuple[str, str]], dict[str, str]]:
    from urllib.parse import parse_qsl  # noqa: PLC0415

    pairs = parse_qsl(body.decode("utf-8", errors="replace"), keep_blank_values=True)
    return pairs, dict(pairs)


class _Pages:
    """Turns service results into HTTP responses for one router."""

    def __init__(self, authz: AuthorizationService, ui: UiState, prefix: str) -> None:
        self.authz = authz
        self.ui = ui
        self.prefix = prefix
        self.static_url = f"{prefix}/static"
        self.secure = authz.settings.cookie_secure
        self.browser_cookie = authz.cookies.browser

    def locale_for(self, request: Request, ui_locales: str | None = None) -> str:
        return negotiate_locale(
            self.ui.settings,
            ui_locales=ui_locales,
            accept_language=request.headers.get("accept-language"),
        )

    def set_cookies(self, response: Response, updates: Iterable[CookieUpdate]) -> None:
        for update in updates:
            if update.value is None:
                response.delete_cookie(update.name, path="/", secure=self.secure, httponly=True)
            else:
                response.set_cookie(
                    update.name,
                    update.value,
                    max_age=update.max_age,
                    path="/",
                    secure=self.secure,
                    httponly=True,
                    samesite="lax",
                )

    def html(
        self,
        request: Request,
        template: str,
        *,
        status: int = 200,
        ui_locales: str | None = None,
        form_targets: Iterable[str] = (),
        **context: object,
    ) -> Response:
        extra = self.ui.settings.extra_stylesheet
        headers = security_headers(
            form_targets=form_targets, extra_style_origins=[origin_of(extra)] if extra else []
        )
        loaded = self.ui.runtime
        if loaded is None:
            return Response(_UNAVAILABLE, status_code=503, headers=headers, media_type="text/plain")
        locale = self.locale_for(request, ui_locales)
        body = loaded.render(
            template, locale, static_url=self.static_url, prefix=self.prefix, **context
        )
        return HTMLResponse(body, status_code=status, headers=headers)

    def error_page(self, request: Request, page: ErrorPage) -> Response:
        response = self.html(
            request,
            "error.html",
            status=page.status,
            message=page.message,
            description=page.description,
            error=page.error,
        )
        self.set_cookies(response, page.cookies)
        return response

    def respond(self, request: Request, step: AuthorizationStep, *, after_post: bool) -> Response:
        if isinstance(step, ErrorPage):
            return self.error_page(request, step)
        if isinstance(step, Redirect):
            response: Response = RedirectResponse(step.url, status_code=303 if after_post else 302)
            response.headers.update({"Cache-Control": "no-store", "Pragma": "no-cache"})
        else:
            response = RedirectResponse(f"{self.prefix}/{step.page}?tx={step.tx}", status_code=303)
            response.headers.update(security_headers())
        self.set_cookies(response, step.cookies)
        return response

    def csrf(self, request: Request, tx: str, form_name: str) -> str:
        key = request.cookies.get(self.browser_cookie, "")
        return csrf_token(key.encode(), tx, form_name)

    def csrf_ok(self, request: Request, tx: str, form_name: str, form: dict[str, str]) -> bool:
        key = request.cookies.get(self.browser_cookie)
        return key is not None and verify_csrf(key.encode(), tx, form_name, form.get("csrf"))

    def forbidden(self, request: Request) -> Response:
        return self.error_page(
            request, ErrorPage("invalid_request", "CSRF check failed", 403, message=_CSRF_FAILED)
        )

    def too_large(self, request: Request) -> Response:
        return self.error_page(
            request, ErrorPage("invalid_request", "the request is too large", status=413)
        )

    @staticmethod
    async def read_form(request: Request) -> tuple[list[tuple[str, str]], dict[str, str]] | None:
        declared = request.headers.get("content-length")
        if declared is not None and declared.isdigit() and int(declared) > MAX_BODY_BYTES:
            return None
        body = await request.body()
        if len(body) > MAX_BODY_BYTES:
            return None
        return _single_form(body)

    def login(self, request: Request, view: LoginView, *, status: int = 200) -> Response:
        return self.html(
            request,
            "login.html",
            status=status,
            ui_locales=view.ui_locales,
            view=view,
            csrf=self.csrf(request, view.tx, _LOGIN),
        )

    def patient(self, request: Request, view: PatientView) -> Response:
        return self.html(
            request,
            "patient.html",
            ui_locales=view.ui_locales,
            view=view,
            csrf=self.csrf(request, view.tx, _PATIENT),
        )

    def consent(self, request: Request, view: ConsentView) -> Response:
        return self.html(
            request,
            "consent.html",
            ui_locales=view.ui_locales,
            form_targets=view.client.redirect_uris,
            view=view,
            csrf=self.csrf(request, view.tx, _CONSENT),
        )


def ui_router(authz: AuthorizationService, ui: UiState, *, prefix: str = "/authorize") -> APIRouter:
    """Return the authorization endpoint and UI step routes.

    Args:
        authz: The authorization service.
        ui: The UI state; call ``await ui.load()`` at application startup.
        prefix: The authorization endpoint path; the steps live under it.
    """
    router = APIRouter()
    pages = _Pages(authz, ui, prefix)
    static_url = pages.static_url

    # --- the authorization endpoint ----------------------------------------------------------

    @router.get(prefix, summary="Authorization endpoint", response_model=None)
    async def authorize_get(request: Request) -> Response:
        step = await authz.start(request.query_params.multi_items(), request=_context(request))
        return pages.respond(request, step, after_post=False)

    @router.post(prefix, summary="Authorization endpoint (POST)", response_model=None)
    async def authorize_post(request: Request) -> Response:
        read = await pages.read_form(request)
        if read is None:
            return pages.too_large(request)
        pairs, _ = read
        step = await authz.start(
            pairs, request=_context(request), body_size=len(await request.body())
        )
        return pages.respond(request, step, after_post=True)

    # --- sign-in ----------------------------------------------------------------------------

    @router.get(
        f"{prefix}/{_LOGIN}",
        include_in_schema=False,
        summary="Show the sign-in page of an authorization request.",
        response_model=None,
    )
    async def login_get(request: Request, tx: str = "") -> Response:
        view = await authz.login_view(tx, request=_context(request))
        if isinstance(view, ErrorPage):
            return pages.error_page(request, view)
        return pages.login(request, view)

    @router.post(
        f"{prefix}/{_LOGIN}",
        include_in_schema=False,
        summary="Check the sign-in form and continue the authorization request.",
        response_model=None,
    )
    async def login_post(request: Request, tx: str = "") -> Response:
        read = await pages.read_form(request)
        if read is None:
            return pages.too_large(request)
        _, form = read
        if not pages.csrf_ok(request, tx, _LOGIN, form):
            return pages.forbidden(request)
        result = await authz.submit_login(tx, form, request=_context(request, form))
        if isinstance(result, LoginView):
            return pages.login(request, result, status=400)
        return pages.respond(request, result, after_post=True)

    # --- patient picker ---------------------------------------------------------------------

    @router.get(
        f"{prefix}/{_PATIENT}",
        include_in_schema=False,
        summary="Show the patient picker, optionally filtered by ``q``.",
        response_model=None,
    )
    async def patient_get(request: Request, tx: str = "", q: str | None = None) -> Response:
        view = await authz.patient_view(tx, q or None, request=_context(request))
        if isinstance(view, ErrorPage):
            return pages.error_page(request, view)
        return pages.patient(request, view)

    @router.post(
        f"{prefix}/{_PATIENT}",
        include_in_schema=False,
        summary="Record the chosen patient and continue the authorization request.",
        response_model=None,
    )
    async def patient_post(request: Request, tx: str = "") -> Response:
        read = await pages.read_form(request)
        if read is None:
            return pages.too_large(request)
        _, form = read
        if not pages.csrf_ok(request, tx, _PATIENT, form):
            return pages.forbidden(request)
        result = await authz.select_patient(
            tx, form.get("patient_id", ""), request=_context(request, form)
        )
        if isinstance(result, PatientView):
            return pages.patient(request, result)
        return pages.respond(request, result, after_post=True)

    # --- consent ----------------------------------------------------------------------------

    @router.get(
        f"{prefix}/{_CONSENT}",
        include_in_schema=False,
        summary="Show the consent page listing the requested access.",
        response_model=None,
    )
    async def consent_get(request: Request, tx: str = "") -> Response:
        view = await authz.consent_view(tx, request=_context(request))
        if isinstance(view, ErrorPage):
            return pages.error_page(request, view)
        return pages.consent(request, view)

    @router.post(
        f"{prefix}/{_CONSENT}",
        include_in_schema=False,
        summary="Record the user's consent decision and redirect to the app.",
        response_model=None,
    )
    async def consent_post(request: Request, tx: str = "") -> Response:
        read = await pages.read_form(request)
        if read is None:
            return pages.too_large(request)
        pairs, form = read
        if not pages.csrf_ok(request, tx, _CONSENT, form):
            return pages.forbidden(request)
        approved = [value for name, value in pairs if name == "scopes"]
        step = await authz.submit_consent(
            tx,
            approve=form.get("decision") == "approve",
            approved=approved if "scopes_present" in form else None,
            request=_context(request, form),
        )
        return pages.respond(request, step, after_post=True)

    # --- logout -----------------------------------------------------------------------------

    @router.post(
        f"{prefix}/{_LOGOUT}",
        include_in_schema=False,
        summary="End the user's sign-in session.",
        response_model=None,
    )
    async def logout(request: Request) -> Response:
        updates = await authz.logout(request=_context(request))
        response = pages.html(request, "logged_out.html")
        pages.set_cookies(response, updates)
        return response

    # --- static files -----------------------------------------------------------------------

    @router.get(
        f"{static_url}/{{name}}",
        include_in_schema=False,
        summary="Serve the default UI's stylesheet and images.",
        response_model=None,
    )
    async def static(name: str) -> Response:
        loaded = ui.runtime
        content = None if loaded is None else loaded.static.get(name)
        if content is None:
            return Response(status_code=404)
        return Response(
            content,
            media_type="text/css",
            headers={"Cache-Control": "public, max-age=3600", "X-Content-Type-Options": "nosniff"},
        )

    return router
