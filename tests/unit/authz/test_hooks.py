from __future__ import annotations

from datetime import UTC, datetime

import anyio.to_thread
import pytest

from fracm.authz import RequestContext
from fracm.authz.errors import AuthorizationError, InvalidClient, TokenEndpointError
from fracm.authz.events import (
    AuthorizationEvent,
    AuthorizationEventType,
    dispatch,
)
from fracm.authz.hooks import (
    AuthenticatedUser,
    ConsentDecision,
    ConsentOutcome,
    DevUser,
    DevUserAuthenticator,
    IdentityScopePolicy,
    LoginFailure,
    SameUserLaunchAuthorizer,
)
from fracm.clients import validate_client
from fracm.config import ConfigurationError, UiSettings
from fracm.context import LaunchContext
from fracm.scopes import parse_scopes
from tests.support.clients import FAST_HASHER, public_draft, registry_settings

pytestmark = pytest.mark.anyio
NOW = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)
LOCAL = "http://localhost:8000"
REQUEST = RequestContext(base_url=LOCAL)


class Clock:
    def now(self) -> datetime:
        return NOW


def dev_settings(issuer: str = LOCAL, *, allow: bool = True) -> object:
    return registry_settings(
        issuer=issuer,
        allow_http_loopback=True,
        ui=UiSettings(allow_insecure_dev_authenticator=allow),
    )


async def authenticator() -> DevUserAuthenticator:
    return await DevUserAuthenticator.create(
        dev_settings(),  # type: ignore[arg-type]
        {
            "alice": DevUser("wonderland", "Alice", fhir_user="Practitioner/1"),
            "bob": DevUser("builder", "Bob", is_patient_of="123"),
        },
        hasher=FAST_HASHER,
        clock=Clock(),
    )


async def test_dev_authenticator_success_and_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    auth = await authenticator()
    threaded: list[str] = []
    real = anyio.to_thread.run_sync

    async def recording(func: object, *args: object) -> object:
        threaded.append(getattr(func, "__name__", ""))
        return await real(func, *args)  # type: ignore[arg-type]

    monkeypatch.setattr(anyio.to_thread, "run_sync", recording)
    user = await auth.authenticate({"username": "alice", "password": "wonderland"}, request=REQUEST)
    assert user == AuthenticatedUser(
        "alice", NOW, "Alice", amr=("pwd",), fhir_user="Practitioner/1"
    )
    assert threaded == ["verify"]
    wrong = await auth.authenticate({"username": "alice", "password": "x"}, request=REQUEST)
    unknown = await auth.authenticate({"username": "eve", "password": "x"}, request=REQUEST)
    assert wrong == unknown == LoginFailure()
    assert await auth.authenticate({}, request=REQUEST) == LoginFailure()
    bob = await auth.lookup("bob")
    assert bob is not None
    assert bob.is_patient_of == "123"
    assert await auth.lookup("eve") is None


async def test_dev_authenticator_form_fields() -> None:
    auth = await authenticator()
    fields = auth.login_form_fields(login_hint="alice", current_user=None)
    assert [(f.name, f.type, f.value) for f in fields] == [
        ("username", "text", "alice"),
        ("password", "password", None),
    ]


@pytest.mark.parametrize(
    ("issuer", "allow"),
    [(LOCAL, False), ("https://auth.example.org", True)],
)
async def test_dev_authenticator_refuses_unsafe_setups(issuer: str, allow: bool) -> None:
    with pytest.raises(ConfigurationError, match="never use it in production"):
        await DevUserAuthenticator.create(
            dev_settings(issuer, allow=allow),  # type: ignore[arg-type]
            {},
            hasher=FAST_HASHER,
        )


async def test_default_policies() -> None:
    user = AuthenticatedUser("u1", NOW, "U")
    client = validate_client(public_draft(), registry_settings(), now=NOW)
    requested = parse_scopes("patient/*.rs")
    assert await IdentityScopePolicy().allowed(user=user, client=client, requested=requested) is (
        requested
    )
    launches = SameUserLaunchAuthorizer()
    context = LaunchContext()
    for bound, expected in [(None, True), ("u1", True), ("u2", False)]:
        allowed = await launches.authorize(
            user=user, client_id="app", launch_user_id=bound, context=context
        )
        assert allowed is expected
    assert ConsentDecision(ConsentOutcome.ASK).scope_override is None


class Recorder:
    def __init__(self) -> None:
        self.events: list[AuthorizationEvent] = []

    async def on_event(self, event: AuthorizationEvent) -> None:
        self.events.append(event)


class Broken:
    async def on_event(self, event: AuthorizationEvent) -> None:
        raise RuntimeError("boom")


async def test_dispatch_isolates_listener_errors(caplog: pytest.LogCaptureFixture) -> None:
    recorder = Recorder()
    event = AuthorizationEvent(AuthorizationEventType.CODE_ISSUED, "app", NOW, user_id="u1")
    assert event.details == {}
    await dispatch([Broken(), recorder], event)
    assert recorder.events == [event]
    assert "Broken failed for code-issued" in caplog.text
    seen: list[str] = []
    await dispatch([Broken()], event, lambda listener, e, exc: seen.append(str(exc)))
    assert seen == ["boom"]


def test_errors() -> None:
    error = AuthorizationError(
        "invalid_request", "missing state", redirectable=True, redirect_uri="https://a/cb"
    )
    assert (error.error, error.description, error.redirectable) == (
        "invalid_request",
        "missing state",
        True,
    )
    assert str(error) == "invalid_request: missing state"
    token_error = TokenEndpointError("invalid_grant", "code replayed")
    assert token_error.status == 400
    client_error = InvalidClient()
    assert (client_error.error, client_error.status) == ("invalid_client", 401)
