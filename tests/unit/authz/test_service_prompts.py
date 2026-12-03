"""AuthorizationService: OIDC prompt and max_age, sessions, EHR launches and policies."""

from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import pytest

from fracm.authz import (
    ConsentDecision,
    ConsentOutcome,
    ConsentView,
    EncounterSummary,
    ErrorPage,
    Interact,
    LaunchContext,
    LoginView,
    PatientSummary,
    Redirect,
)
from fracm.clients import ClientStatus, token_digest
from fracm.config import ConfigurationError
from fracm.scopes import NegotiationPolicy, parse_scopes
from fracm.storage.records import LaunchRecord, RefreshFamily
from tests.support.authz import (
    PASSWORD,
    VERIFIER,
    Harness,
    authorize_params,
    authz_settings,
    make_harness,
)
from tests.support.clients import R4, REDIRECT

if TYPE_CHECKING:
    from fracm.authz import AuthenticatedUser, AuthorizationStep
    from fracm.clients import Client
    from fracm.scopes import ScopeSet

pytestmark = pytest.mark.anyio


def query(step: object) -> dict[str, str]:
    assert isinstance(step, Redirect), step
    return {k: v[0] for k, v in parse_qs(urlsplit(step.url).query).items()}


async def start(h: Harness, **overrides: str | None) -> AuthorizationStep:
    return await h.step(await h.authz.start(authorize_params(**overrides), request=h.jar.request()))


async def login(h: Harness, tx: str, **form: str) -> object:
    data = {"username": "alice", "password": PASSWORD, **form}
    result = await h.authz.submit_login(tx, data, request=h.jar.request())
    h.jar.apply(result)
    return result


async def signed_in(h: Harness) -> None:
    """Complete one flow so that the browser has a session and remembered consent."""
    step = await start(h)
    assert isinstance(step, Interact)
    consent = await login(h, step.tx)
    assert isinstance(consent, Interact)
    assert "code" in query(
        await h.step(
            await h.authz.submit_consent(consent.tx, approve=True, request=h.jar.request())
        )
    )


@pytest.fixture
async def h() -> Harness:
    harness = await make_harness()
    harness.directory.patients["alice"] = [PatientSummary("p1", "Ann")]
    return harness


def test_issuer_required() -> None:
    from fracm.authz import AuthorizationService  # noqa: PLC0415

    settings = authz_settings(
        issuer=None,
        capabilities=frozenset({"launch-standalone", "client-public"}),
        backend_services_enabled=False,
    )
    with pytest.raises(ConfigurationError, match="issuer"):
        AuthorizationService(
            settings=settings,
            clients=None,  # type: ignore[arg-type]
            sessions=None,  # type: ignore[arg-type]
            tokens=None,  # type: ignore[arg-type]
            authenticator=None,  # type: ignore[arg-type]
            directory=None,  # type: ignore[arg-type]
        )


@pytest.mark.smart("OIDC-02")
async def test_prompt_none(h: Harness) -> None:
    assert query(await start(h, prompt="none"))["error"] == "login_required"
    await signed_in(h)
    assert "code" in query(await start(h, prompt="none"))
    # Consent no longer covers a wider request.
    wider = await start(
        h, prompt="none", scope="launch/patient patient/*.rs openid fhirUser launch/encounter"
    )
    assert query(wider)["error"] == "consent_required"
    assert query(await start(h, prompt="none select_account"))["error"] == (
        "account_selection_required"
    )
    h.directory.patients["alice"].append(PatientSummary("p2", "Bob"))
    assert query(await start(h, prompt="none"))["error"] == "interaction_required"


@pytest.mark.smart("OIDC-01")
async def test_prompt_login_consent_and_max_age(h: Harness) -> None:
    await signed_in(h)
    forced = await start(h, prompt="login")
    assert isinstance(forced, Interact)
    assert forced.page == "login"
    h.clock.advance(seconds=30)
    assert isinstance(await start(h, max_age="10"), Interact)
    assert "code" in query(await start(h, max_age="60"))
    again = await start(h, prompt="consent")
    assert isinstance(again, Interact)
    assert again.page == "consent"


async def test_select_account_continue_and_switch(h: Harness) -> None:
    await signed_in(h)
    h.authenticator.add("bob")
    h.directory.patients["bob"] = [PatientSummary("p9", "Zed")]
    old_cookie = h.jar.cookies[h.authz.cookies.session]
    step = await start(h, prompt="select_account")
    assert isinstance(step, Interact)
    view = await h.authz.login_view(step.tx, request=h.jar.request())
    assert isinstance(view, LoginView)
    assert view.current_user is not None
    assert view.current_user.id == "alice"
    kept = await h.authz.submit_login(step.tx, {"account": "continue"}, request=h.jar.request())
    assert "code" in query(kept)
    # Switching ends the old session.
    step = await start(h, prompt="select_account")
    assert isinstance(step, Interact)
    switched = await login(h, step.tx, username="bob")
    assert isinstance(switched, Interact)
    assert h.jar.cookies[h.authz.cookies.session] != old_cookie
    assert await h.authz.sessions.resolve(old_cookie) is None


async def test_continue_without_session_asks_to_sign_in(h: Harness) -> None:
    step = await start(h)
    assert isinstance(step, Interact)
    view = await h.authz.submit_login(step.tx, {"account": "continue"}, request=h.jar.request())
    assert isinstance(view, LoginView)
    assert view.error is not None


async def test_session_of_removed_user_needs_login(h: Harness) -> None:
    await signed_in(h)
    del h.authenticator.users["alice"]
    step = await start(h)
    assert isinstance(step, Interact)
    assert step.page == "login"


async def test_steps_check_status_session_and_client(h: Harness) -> None:
    step = await start(h)
    assert isinstance(step, Interact)
    # Consent before sign-in, patient before sign-in.
    assert isinstance(await h.authz.consent_view(step.tx, request=h.jar.request()), ErrorPage)
    assert isinstance(
        await h.authz.select_patient(step.tx, "p1", request=h.jar.request()), ErrorPage
    )
    assert isinstance(await h.authz.patient_view(step.tx, None, request=h.jar.request()), ErrorPage)
    assert isinstance(
        await h.authz.submit_consent(step.tx, approve=True, request=h.jar.request()), ErrorPage
    )
    h.directory.patients["alice"].append(PatientSummary("p2", "Bob"))
    picker = await login(h, step.tx)
    assert isinstance(picker, Interact)
    assert picker.page == "patient"
    # A second login on the same transaction is refused.
    assert isinstance(await login(h, picker.tx), ErrorPage)
    # Another browser session cannot continue it.
    stolen = h.jar.request()
    del h.jar.cookies[h.authz.cookies.session]
    assert isinstance(
        await h.authz.patient_view(picker.tx, None, request=h.jar.request()), ErrorPage
    )
    # A disabled client ends the transaction.
    await h.clients.set_status("app", ClientStatus.DISABLED, actor=None)
    gone = await h.authz.patient_view(picker.tx, None, request=stolen)
    assert isinstance(gone, ErrorPage)
    assert "no longer available" in gone.description


async def test_logout_ends_session_and_online_refresh(h: Harness) -> None:
    await signed_in(h)
    session = await h.authz.sessions.resolve(h.jar.cookies[h.authz.cookies.session])
    assert session is not None
    family = RefreshFamily(
        uuid4(),
        "app",
        "alice",
        R4,
        "online_access",
        "online",
        uuid4(),
        session.auth_time,
        session.auth_time,
        session.auth_time + timedelta(days=1),
        session_id=session.id,
    )
    async with h.storage() as uow:
        await uow.refresh_tokens.create_family(family)
    updates = await h.authz.logout(request=h.jar.request())
    assert updates[0].value is None
    assert await h.authz.sessions.resolve(h.jar.cookies[h.authz.cookies.session]) is None
    async with h.storage() as uow:
        stored = await uow.refresh_tokens.get_family(family.id)
    assert stored is not None
    assert stored.revoked_at is not None
    assert await h.authz.logout(request=h.jar.request())  # no session: still clears


async def test_consent_revoke(h: Harness) -> None:
    await signed_in(h)
    assert await h.authz.consents.revoke("alice") == 1
    step = await start(h)
    assert isinstance(step, Interact)
    assert step.page == "consent"


# --- EHR launch ----------------------------------------------------------------------------


async def add_launch(h: Harness, value: str, **overrides: object) -> None:
    now = h.clock.now()
    data: dict[str, object] = {
        "id": uuid4(),
        "launch_digest": token_digest(value),
        "client_id": "app",
        "context": LaunchContext(patient="ehr-1", encounter="enc-1").to_json(),
        "created_at": now,
        "expires_at": now + timedelta(minutes=5),
        "user_id": "alice",
    }
    data.update(overrides)
    async with h.storage() as uow:
        await uow.launches.add(LaunchRecord(**data))  # type: ignore[arg-type]


EHR = "launch launch/patient patient/*.rs openid"


@pytest.mark.smart("SMART-LAUNCH-09")
async def test_ehr_launch_uses_launch_context(h: Harness) -> None:
    await add_launch(h, "L1")
    step = await start(h, scope=EHR, launch="L1")
    assert isinstance(step, Interact)
    consent = await login(h, step.tx)
    assert isinstance(consent, Interact)
    view = await h.authz.consent_view(consent.tx, request=h.jar.request())
    assert isinstance(view, ConsentView)
    assert view.patient_id == "ehr-1"
    code = query(await h.authz.submit_consent(consent.tx, approve=True, request=h.jar.request()))[
        "code"
    ]
    redeemed = await h.authz.redeem_code(
        code, client=await h.clients.get("app"), redirect_uri=REDIRECT, code_verifier=VERIFIER
    )
    assert redeemed.context.launch.encounter == "enc-1"
    # Single use.
    again = await start(h, scope=EHR, launch="L1")
    assert query(again)["error"] == "invalid_request"


@pytest.mark.parametrize(
    ("value", "overrides", "error"),
    [
        ("missing", {}, "invalid_request"),
        ("L2", {"client_id": "other"}, "invalid_request"),
        ("L3", {"user_id": "mallory"}, "access_denied"),
    ],
)
async def test_bad_launches(
    h: Harness, value: str, overrides: dict[str, object], error: str
) -> None:
    from tests.support.clients import public_draft  # noqa: PLC0415

    await h.clients.create(public_draft(client_id="other"), actor=None)
    if value != "missing":
        await add_launch(h, value, **overrides)
    step = await start(h, scope=EHR, launch=value)
    assert isinstance(step, Interact)
    assert query(await login(h, step.tx))["error"] == error


async def test_single_encounter_is_selected(h: Harness) -> None:
    h.directory.encounter_map["p1"] = [EncounterSummary("e1", "Visit")]
    step = await start(h, scope="launch/patient launch/encounter patient/*.rs")
    assert isinstance(step, Interact)
    consent = await login(h, step.tx)
    assert isinstance(consent, Interact)
    code = query(await h.authz.submit_consent(consent.tx, approve=True, request=h.jar.request()))[
        "code"
    ]
    redeemed = await h.authz.redeem_code(
        code, client=await h.clients.get("app"), redirect_uri=REDIRECT, code_verifier=VERIFIER
    )
    assert redeemed.context.launch.encounter == "e1"


# --- policies --------------------------------------------------------------------------------


class Decide:
    def __init__(self, decision: ConsentDecision) -> None:
        self.decision = decision

    async def decide(
        self,
        *,
        user: AuthenticatedUser,
        client: Client,
        scopes: ScopeSet,
        remembered: ScopeSet | None,
    ) -> ConsentDecision:
        del user, client, scopes, remembered
        return self.decision


class Narrow:
    async def allowed(
        self, *, user: AuthenticatedUser, client: Client, requested: ScopeSet
    ) -> ScopeSet:
        del user, client, requested
        return parse_scopes("launch/patient patient/Observation.rs")


async def test_consent_policy_deny_and_approve_with_override() -> None:
    denied = await make_harness(consent=Decide(ConsentDecision(ConsentOutcome.DENY)))
    denied.directory.patients["alice"] = [PatientSummary("p1", "Ann")]
    step = await start(denied)
    assert isinstance(step, Interact)
    assert query(await login(denied, step.tx))["error"] == "access_denied"

    override = parse_scopes("launch/patient patient/Patient.rs")
    approved = await make_harness(
        consent=Decide(ConsentDecision(ConsentOutcome.APPROVE, scope_override=override))
    )
    approved.directory.patients["alice"] = [PatientSummary("p1", "Ann")]
    step = await start(approved)
    assert isinstance(step, Interact)
    code = query(await login(approved, step.tx))["code"]
    redeemed = await approved.authz.redeem_code(
        code,
        client=await approved.clients.get("app"),
        redirect_uri=REDIRECT,
        code_verifier=VERIFIER,
    )
    assert {str(s) for s in redeemed.scopes} == {"launch/patient", "patient/Patient.rs"}


async def test_scope_policy_narrows_and_strict_negotiation() -> None:
    narrowed = await make_harness(
        scope_policy=Narrow(), consent=Decide(ConsentDecision(ConsentOutcome.APPROVE))
    )
    narrowed.directory.patients["alice"] = [PatientSummary("p1", "Ann")]
    step = await start(narrowed)
    assert isinstance(step, Interact)
    code = query(await login(narrowed, step.tx))["code"]
    redeemed = await narrowed.authz.redeem_code(
        code,
        client=await narrowed.clients.get("app"),
        redirect_uri=REDIRECT,
        code_verifier=VERIFIER,
    )
    assert {str(s) for s in redeemed.scopes} == {"launch/patient", "patient/Observation.rs"}

    strict = await make_harness(negotiation_policy=NegotiationPolicy.STRICT)
    step = await start(strict, scope="launch/patient patient/NoSuchType.rs")
    assert isinstance(step, Interact)
    assert query(await login(strict, step.tx))["error"] == "invalid_scope"


async def test_transaction_for_removed_endpoint_is_closed(h: Harness) -> None:
    step = await start(h)
    assert isinstance(step, Interact)
    h.authz.settings = authz_settings(endpoints=(authz_settings().endpoints[1],))
    view = await h.authz.login_view(step.tx, request=h.jar.request())
    assert isinstance(view, ErrorPage)


async def test_pre_authorized_client_skips_consent(h: Harness) -> None:
    from dataclasses import replace as dc_replace  # noqa: PLC0415

    client = await h.clients.get("app")
    async with h.storage() as uow:
        await uow.clients.update(
            dc_replace(client, pre_authorized=True, version=client.version + 1),
            expected_version=client.version,
        )
    step = await start(h)
    assert isinstance(step, Interact)
    assert "code" in query(await login(h, step.tx))
