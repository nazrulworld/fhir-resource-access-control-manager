"""AuthorizationService: the standalone launch flow (spec US1 scenarios 1-7)."""

from __future__ import annotations

from typing import TYPE_CHECKING
from urllib.parse import parse_qs, urlsplit

import pytest

from fracm.authz import (
    ConsentView,
    ErrorPage,
    Interact,
    LoginView,
    PatientSummary,
    PatientView,
    Redirect,
    TokenEndpointError,
)
from fracm.authz.events import AuthorizationEventType
from tests.support.authz import (
    PASSWORD,
    VERIFIER,
    Harness,
    authorize_params,
    make_harness,
)
from tests.support.clients import AUTH, REDIRECT

if TYPE_CHECKING:
    from fracm.authz import AuthorizationStep

pytestmark = pytest.mark.anyio
PATIENTS = [PatientSummary("p1", "Ann Smith"), PatientSummary("p2", "Bob Jones")]


def query(step: AuthorizationStep) -> dict[str, str]:
    assert isinstance(step, Redirect), step
    assert step.url.startswith(REDIRECT + "?")
    return {k: v[0] for k, v in parse_qs(urlsplit(step.url).query).items()}


async def start(h: Harness, **overrides: str | None) -> AuthorizationStep:
    return await h.step(await h.authz.start(authorize_params(**overrides), request=h.jar.request()))


async def login(h: Harness, tx: str, user: str = "alice", password: str = PASSWORD) -> object:
    result = await h.authz.submit_login(
        tx, {"username": user, "password": password}, request=h.jar.request()
    )
    h.jar.apply(result)
    return result


async def approve(h: Harness, tx: str, scopes: list[str] | None = None) -> AuthorizationStep:
    return await h.step(
        await h.authz.submit_consent(tx, approve=True, approved=scopes, request=h.jar.request())
    )


async def full_flow(h: Harness, **overrides: str | None) -> dict[str, str]:
    step = await start(h, **overrides)
    if isinstance(step, Redirect):
        return query(step)
    assert isinstance(step, Interact)
    step = await login(h, step.tx)  # type: ignore[assignment]
    if isinstance(step, Interact) and step.page == "patient":
        step = await h.step(
            await h.authz.select_patient(step.tx, "p1", request=h.jar.request())  # type: ignore[arg-type]
        )
    if isinstance(step, Interact) and step.page == "consent":
        step = await approve(h, step.tx)
    assert isinstance(step, Redirect)
    return query(step)


@pytest.fixture
async def h() -> Harness:
    harness = await make_harness()
    harness.directory.patients["alice"] = list(PATIENTS)
    return harness


@pytest.mark.smart("SMART-LAUNCH-14")
async def test_full_flow_with_patient_picker(h: Harness) -> None:
    step = await start(h)
    assert isinstance(step, Interact)
    assert step.page == "login"
    assert h.authz.cookies.browser in h.jar.cookies
    view = await h.authz.login_view(step.tx, request=h.jar.request())
    assert isinstance(view, LoginView)
    assert [f.name for f in view.fields] == ["username", "password"]
    picked = await login(h, step.tx)
    assert isinstance(picked, Interact)
    assert picked.page == "patient"
    assert h.authz.cookies.session in h.jar.cookies
    patients = await h.authz.patient_view(picked.tx, "ann", request=h.jar.request())
    assert isinstance(patients, PatientView)
    assert [p.id for p in patients.patients] == ["p1"]
    consent = await h.step(await h.authz.select_patient(picked.tx, "p1", request=h.jar.request()))  # type: ignore[arg-type]
    assert isinstance(consent, Interact)
    assert consent.page == "consent"
    view_c = await h.authz.consent_view(consent.tx, request=h.jar.request())
    assert isinstance(view_c, ConsentView)
    assert view_c.patient_id == "p1"
    assert not view_c.no_data_access
    params = query(await approve(h, consent.tx))
    assert params["state"] == "s-1"
    assert params["iss"] == AUTH
    client = await h.clients.get("app")
    redeemed = await h.authz.redeem_code(
        params["code"], client=client, redirect_uri=REDIRECT, code_verifier=VERIFIER
    )
    assert redeemed.context.launch.patient == "p1"
    assert redeemed.context.fhir_user == "Practitioner/alice"
    assert redeemed.nonce == "n-1"
    issued = await h.tokens.issue_for_code(redeemed, client=client)
    assert issued.to_response()["patient"] == "p1"
    assert issued.id_token is not None


async def test_single_patient_skips_picker_and_remembered_consent_skips_consent(
    h: Harness,
) -> None:
    h.directory.patients["alice"] = [PATIENTS[0]]
    first = await full_flow(h)
    assert "code" in first
    # Same browser, signed in, consent remembered: straight back to the app.
    second = query(await start(h, state="s-2"))
    assert second["state"] == "s-2"
    assert "code" in second


async def test_patient_user_gets_own_record(h: Harness) -> None:
    h.authenticator.add("pat", is_patient_of="me-1")
    step = await start(h)
    assert isinstance(step, Interact)
    consent = await login(h, step.tx, "pat")
    assert isinstance(consent, Interact)
    view = await h.authz.consent_view(consent.tx, request=h.jar.request())
    assert isinstance(view, ConsentView)
    assert view.patient_id == "me-1"


@pytest.mark.smart("SMART-LAUNCH-08")
async def test_patient_scope_without_patient_is_access_denied(h: Harness) -> None:
    h.directory.patients["alice"] = []
    step = await start(h)
    assert isinstance(step, Interact)
    params = query(await login(h, step.tx))  # type: ignore[arg-type]
    assert params["error"] == "access_denied"
    assert params["iss"] == AUTH


async def test_login_failure_and_bad_patient_rerender(h: Harness) -> None:
    step = await start(h)
    assert isinstance(step, Interact)
    failed = await login(h, step.tx, password="wrong")
    assert isinstance(failed, LoginView)
    assert failed.error == "The sign-in details are not correct."
    picked = await login(h, step.tx)
    assert isinstance(picked, Interact)
    retry = await h.authz.select_patient(picked.tx, "someone-else", request=h.jar.request())
    assert isinstance(retry, PatientView)
    assert retry.error is not None
    empty = await h.authz.select_patient(picked.tx, "", request=h.jar.request())
    assert isinstance(empty, PatientView)


async def test_deny(h: Harness) -> None:
    h.directory.patients["alice"] = [PATIENTS[0]]
    step = await start(h)
    assert isinstance(step, Interact)
    consent = await login(h, step.tx)
    assert isinstance(consent, Interact)
    denied = await h.authz.submit_consent(consent.tx, approve=False, request=h.jar.request())
    assert query(denied)["error"] == "access_denied"
    assert query(denied)["state"] == "s-1"
    kinds = [e.type for e in h.recorder.events]
    assert AuthorizationEventType.CONSENT_DENIED in kinds
    # The transaction is gone.
    gone = await h.authz.consent_view(consent.tx, request=h.jar.request())
    assert isinstance(gone, ErrorPage)


async def test_partial_approval_narrows_the_grant(h: Harness) -> None:
    h.directory.patients["alice"] = [PATIENTS[0]]
    step = await start(h)
    assert isinstance(step, Interact)
    consent = await login(h, step.tx)
    assert isinstance(consent, Interact)
    params = query(await approve(h, consent.tx, ["launch/patient", "openid"]))
    client = await h.clients.get("app")
    redeemed = await h.authz.redeem_code(
        params["code"], client=client, redirect_uri=REDIRECT, code_verifier=VERIFIER
    )
    assert {str(s) for s in redeemed.scopes} >= {"openid"}
    assert not any("patient/" in str(s) for s in redeemed.scopes)
    assert redeemed.context.fhir_user == "Practitioner/alice"


@pytest.mark.smart("RFC7636-03")
async def test_code_checks_single_use_and_replay(h: Harness) -> None:
    h.directory.patients["alice"] = [PATIENTS[0]]
    client = await h.clients.get("app")
    for bad in [
        {"redirect_uri": REDIRECT + "x", "code_verifier": VERIFIER},
        {"redirect_uri": REDIRECT, "code_verifier": "w" * 43},
    ]:
        code = (await full_flow(h))["code"]
        with pytest.raises(TokenEndpointError) as info:
            await h.authz.redeem_code(code, client=client, **bad)
        assert info.value.error == "invalid_grant"

    code = (await full_flow(h))["code"]
    from dataclasses import replace  # noqa: PLC0415

    with pytest.raises(TokenEndpointError, match="another client"):
        await h.authz.redeem_code(
            code,
            client=replace(client, client_id="other"),
            redirect_uri=REDIRECT,
            code_verifier=VERIFIER,
        )

    code = (await full_flow(h))["code"]
    redeemed = await h.authz.redeem_code(
        code, client=client, redirect_uri=REDIRECT, code_verifier=VERIFIER
    )
    issued = await h.tokens.issue_for_code(redeemed, client=client)
    with pytest.raises(TokenEndpointError, match="already used"):
        await h.authz.redeem_code(
            code, client=client, redirect_uri=REDIRECT, code_verifier=VERIFIER
        )
    from joserfc import jwt  # noqa: PLC0415

    from tests.support.authz import KEYS  # noqa: PLC0415

    jti = jwt.decode(issued.access_token, (await KEYS.signing_key()).key).claims["jti"]
    async with h.storage() as uow:
        record = await uow.access_tokens.get(jti)
    assert record is not None
    assert record.revoked_at is not None
    assert AuthorizationEventType.CODE_REPLAYED in [e.type for e in h.recorder.events]


async def test_code_expires_after_60_seconds(h: Harness) -> None:
    h.directory.patients["alice"] = [PATIENTS[0]]
    code = (await full_flow(h))["code"]
    h.clock.advance(seconds=61)
    with pytest.raises(TokenEndpointError, match="invalid or expired"):
        await h.authz.redeem_code(
            code, client=await h.clients.get("app"), redirect_uri=REDIRECT, code_verifier=VERIFIER
        )


async def test_events_never_contain_secrets(h: Harness) -> None:
    h.directory.patients["alice"] = [PATIENTS[0]]
    code = (await full_flow(h))["code"]
    await h.authz.redeem_code(
        code, client=await h.clients.get("app"), redirect_uri=REDIRECT, code_verifier=VERIFIER
    )
    kinds = [e.type for e in h.recorder.events]
    assert kinds == [
        AuthorizationEventType.STARTED,
        AuthorizationEventType.CONSENT_GIVEN,
        AuthorizationEventType.CODE_ISSUED,
        AuthorizationEventType.CODE_EXCHANGED,
    ]
    dumped = repr(h.recorder.events)
    for secret in [code, VERIFIER, PASSWORD, *h.jar.cookies.values()]:
        assert secret not in dumped


async def test_empty_grant_shows_no_data_notice(h: Harness) -> None:
    step = await start(h, scope="patient/Observation.cruds", aud=None, resource=None)
    assert isinstance(step, Redirect)  # aud is required
    step = await start(h, scope="user/Observation.rs")  # not allowed for the client
    assert isinstance(step, Interact)
    consent = await login(h, step.tx)
    assert isinstance(consent, Interact)
    view = await h.authz.consent_view(consent.tx, request=h.jar.request())
    assert isinstance(view, ConsentView)
    assert view.no_data_access
    assert len(view.scopes) == 0


async def test_identity_only_grant_asks_without_data_notice(h: Harness) -> None:
    step = await start(h, scope="openid fhirUser")
    assert isinstance(step, Interact)
    consent = await login(h, step.tx)
    assert isinstance(consent, Interact)
    view = await h.authz.consent_view(consent.tx, request=h.jar.request())
    assert isinstance(view, ConsentView)
    assert not view.no_data_access
    assert view.patient_id is None


async def test_transaction_is_bound_to_the_browser(h: Harness) -> None:
    step = await start(h)
    assert isinstance(step, Interact)
    h.jar.cookies[h.authz.cookies.browser] = "another-browser"
    assert isinstance(await h.authz.login_view(step.tx, request=h.jar.request()), ErrorPage)
    assert isinstance(await h.authz.login_view("not-a-uuid", request=h.jar.request()), ErrorPage)


async def test_untrusted_request_gives_error_page(h: Harness) -> None:
    page = await h.authz.start(
        authorize_params(redirect_uri="https://evil.example.org/"), request=h.jar.request()
    )
    assert isinstance(page, ErrorPage)
    assert page.status == 400
