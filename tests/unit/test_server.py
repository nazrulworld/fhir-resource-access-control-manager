from __future__ import annotations

import base64

import pytest
from fastapi import FastAPI
from pydantic import SecretStr

from fracm.config import ConfigurationError, KeySettings
from fracm.keys import DatabaseKeyProvider
from fracm.server import smart_server
from fracm.storage import InMemorySessionProvider
from tests.support.authz import KEYS, FakeAuthenticator, FakeDirectory
from tests.support.clients import FakeClock, registry_settings

pytestmark = pytest.mark.anyio


def build(**overrides: object) -> object:
    return smart_server(
        settings=registry_settings(**overrides),
        sessions=InMemorySessionProvider(),
        keys=KEYS,
        authenticator=FakeAuthenticator(FakeClock()),
        directory=FakeDirectory(),
    )


def test_custom_assertion_verifier_is_used() -> None:
    class Custom:
        async def verify(self, assertion: str, *, assertion_type: str | None) -> object:
            raise NotImplementedError

    server = smart_server(
        settings=registry_settings(),
        sessions=InMemorySessionProvider(),
        keys=KEYS,
        authenticator=FakeAuthenticator(FakeClock()),
        directory=FakeDirectory(),
        assertions=Custom(),  # type: ignore[arg-type]
    )
    assert len(server.routers) == 4


def test_routes_follow_configured_urls() -> None:
    server = smart_server(
        settings=registry_settings(
            authorization_endpoint="https://auth.example.org/oauth/authorize",
            token_endpoint="https://auth.example.org/oauth/token",
            jwks_uri="https://auth.example.org/keys",
        ),
        sessions=InMemorySessionProvider(),
        keys=KEYS,
        authenticator=FakeAuthenticator(FakeClock()),
        directory=FakeDirectory(),
    )
    paths = {getattr(route, "path", "") for router in server.routers for route in router.routes}
    assert {"/oauth/authorize", "/oauth/token", "/keys", "/oauth/authorize/login"} <= paths


@pytest.mark.parametrize("missing", ["jwks_uri", "authorization_endpoint"])
def test_missing_urls_are_configuration_errors(missing: str) -> None:
    with pytest.raises(ConfigurationError, match=missing):
        build(
            **{
                missing: None,
                "capabilities": frozenset({"client-public"}),
                "backend_services_enabled": False,
            }
        )


async def test_lifespan_loads_ui_and_keys() -> None:
    sessions = InMemorySessionProvider()
    keys = DatabaseKeyProvider(
        settings=KeySettings(
            master_keys={"m": SecretStr(base64.b64encode(b"m" * 32).decode())},
            active_master_key_id="m",
        ),
        sessions=sessions,
    )
    server = smart_server(
        settings=registry_settings(),
        sessions=sessions,
        keys=keys,
        authenticator=FakeAuthenticator(FakeClock()),
        directory=FakeDirectory(),
    )
    app = FastAPI(lifespan=server.lifespan)
    async with server.lifespan(app):
        assert server.ui.runtime is not None
        assert len(await keys.public_keys()) == 2


async def test_periodic_key_check_logs_failures(caplog: pytest.LogCaptureFixture) -> None:
    from datetime import timedelta  # noqa: PLC0415

    import anyio  # noqa: PLC0415

    calls: list[int] = []

    class Flaky:
        async def signing_key(self) -> object:
            raise NotImplementedError

        async def public_keys(self) -> list[object]:
            return []

        async def ensure_current(self) -> None:
            calls.append(1)
            if len(calls) == 2:
                raise RuntimeError("database down")

    server = smart_server(
        settings=registry_settings(),
        sessions=InMemorySessionProvider(),
        keys=Flaky(),  # type: ignore[arg-type]
        authenticator=FakeAuthenticator(FakeClock()),
        directory=FakeDirectory(),
    )
    server.key_check_interval = timedelta(milliseconds=1)
    async with server.lifespan(FastAPI()):
        with anyio.fail_after(5):
            while len(calls) < 4:
                await anyio.sleep(0.001)
    assert "periodic signing key check failed" in caplog.text
    server.key_check_interval = None
    async with server.lifespan(FastAPI()):
        pass


def test_guard_validates_in_process_for_the_server_endpoints() -> None:
    from fracm.config import ConfigurationError, GuardEndpoint  # noqa: PLC0415
    from fracm.guard import Guard, RefuseAll  # noqa: PLC0415
    from fracm.server import SmartServer  # noqa: PLC0415

    server = build()
    assert isinstance(server, SmartServer)
    guard = server.guard()
    assert isinstance(guard, Guard)
    assert [e.base_url for e in guard.settings.endpoints] == [
        "https://ehr.example.org/r4",
        "https://ehr.example.org/r5",
    ]
    assert guard.settings.validation == "in-process"
    only = server.guard(
        [GuardEndpoint(base_url="https://ehr.example.org/r4")], operation_policy=RefuseAll()
    )
    assert len(only.settings.endpoints) == 1
    bare = SmartServer(server.clients, server.tokens, server.authz, server.keys, server.ui)
    with pytest.raises(ConfigurationError, match="smart_server"):
        bare.guard()


def test_app_state_is_wired_only_when_enabled() -> None:
    """Feature 006 (experimental): App State needs an explicit store."""
    from fracm.appstate import AppStateService, InMemoryAppStateStore  # noqa: PLC0415
    from fracm.config import AppStateSettings, ConfigurationError  # noqa: PLC0415
    from fracm.server import SmartServer  # noqa: PLC0415

    plain = build()
    assert isinstance(plain, SmartServer)
    assert plain.app_state is None
    enabled = AppStateSettings(enabled=True, url="https://ehr.example.org/appstate")
    with pytest.raises(ConfigurationError, match="app_state_store"):
        build(app_state=enabled)
    server = smart_server(
        settings=registry_settings(app_state=enabled),
        sessions=InMemorySessionProvider(),
        keys=KEYS,
        authenticator=FakeAuthenticator(FakeClock()),
        directory=FakeDirectory(),
        app_state_store=InMemoryAppStateStore(),
    )
    assert isinstance(server.app_state, AppStateService)
    assert server.app_state.settings.fhir_base_urls == (
        "https://ehr.example.org/r4",
        "https://ehr.example.org/r5",
    )
    assert len(server.routers) == len(plain.routers) + 1


def test_guard_excludes_basic_where_app_state_is_mounted_under_the_fhir_base() -> None:
    """Feature 006 research R10: the guard must not intercept ``{base}/Basic``."""
    from fracm.appstate import InMemoryAppStateStore  # noqa: PLC0415
    from fracm.config import AppStateSettings  # noqa: PLC0415
    from fracm.server import SmartServer  # noqa: PLC0415

    def excluded(app_state: AppStateSettings | None) -> list[tuple[str, ...]]:
        server = smart_server(
            settings=registry_settings(app_state=app_state or AppStateSettings()),
            sessions=InMemorySessionProvider(),
            keys=KEYS,
            authenticator=FakeAuthenticator(FakeClock()),
            directory=FakeDirectory(),
            app_state_store=InMemoryAppStateStore() if app_state else None,
        )
        assert isinstance(server, SmartServer)
        return [e.excluded_paths for e in server.guard().settings.endpoints]

    r4 = "https://ehr.example.org/r4"
    mounted = AppStateSettings(enabled=True, url=None, fhir_base_urls=(r4,))
    assert excluded(mounted) == [("Basic",), ()]
    own = AppStateSettings(enabled=True, url="https://ehr.example.org/appstate")
    assert excluded(own) == [(), ()]
    assert excluded(None) == [(), ()]
