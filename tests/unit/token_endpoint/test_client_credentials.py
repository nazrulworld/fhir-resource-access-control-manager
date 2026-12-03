"""The client credentials grant for backend services (backend-services.html; research R3-R5)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from fracm.authz.errors import TokenEndpointError
from fracm.config import FhirEndpointSettings
from fracm.fhir import FhirVersion
from fracm.scopes import NegotiationPolicy, parse_scopes
from fracm.storage import InMemorySessionProvider
from fracm.token_endpoint import ClientCredentialsGrant, GrantHandler
from fracm.tokens import TokenService
from tests.support.authz import KEYS
from tests.support.clients import (
    R4,
    R5,
    FakeClock,
    backend_draft,
    make_service,
    public_draft,
    registry_settings,
)

if TYPE_CHECKING:
    from fracm.clients import Client, ClientDraft
    from fracm.config import AuthorizationServerSettings

pytestmark = pytest.mark.anyio


@dataclass
class Setup:
    grant: ClientCredentialsGrant
    settings: AuthorizationServerSettings
    sessions: InMemorySessionProvider

    async def client(self, draft: ClientDraft) -> Client:
        service = make_service(self.settings, sessions=self.sessions)
        client, _ = await service.create(draft, actor=None)
        return client


def _setup(
    settings: AuthorizationServerSettings | None = None,
    policy: NegotiationPolicy = NegotiationPolicy.LENIENT,
) -> Setup:
    chosen = settings or registry_settings()
    sessions = InMemorySessionProvider()
    tokens = TokenService(settings=chosen, keys=KEYS, sessions=sessions, clock=FakeClock())
    grant = ClientCredentialsGrant(
        settings=chosen, tokens=tokens, negotiation_policy=policy, clock=FakeClock()
    )
    return Setup(grant, chosen, sessions)


def _form(**values: str) -> dict[str, str]:
    return {"grant_type": "client_credentials", "scope": "system/Observation.rs", **values}


async def _error(setup: Setup, client: Client, form: dict[str, str]) -> str:
    with pytest.raises(TokenEndpointError) as caught:
        await setup.grant.handle(form, client)
    assert caught.value.status == 400
    return caught.value.error


# --- client checks -------------------------------------------------------------------------


@pytest.mark.smart("SMART-BACKEND-01")
async def test_issues_a_token_for_the_only_allowed_endpoint() -> None:
    s = _setup()
    client = await s.client(backend_draft(client_id="b"))
    issued = await s.grant.handle(_form(), client)
    assert issued.scope == "system/Observation.rs"
    assert issued.refresh_token is None
    assert issued.id_token is None
    [record] = s.sessions.store.access_tokens.values()
    assert record.aud == R4


async def test_backend_services_disabled() -> None:
    s = _setup()
    client = await s.client(backend_draft(client_id="b"))
    disabled = _setup(registry_settings(backend_services_enabled=False))
    assert await _error(disabled, client, _form()) == "unsupported_grant_type"


async def test_client_without_the_grant_is_unauthorized() -> None:
    s = _setup()
    app = await s.client(public_draft(client_id="app"))
    assert await _error(s, app, _form()) == "unauthorized_client"


@pytest.mark.smart("SMART-BACKEND-12")
async def test_client_that_is_not_private_key_jwt_is_unauthorized() -> None:
    s = _setup()
    client = await s.client(backend_draft(client_id="b"))
    from dataclasses import replace  # noqa: PLC0415

    from fracm.oauth import TokenEndpointAuthMethod  # noqa: PLC0415

    secretive = replace(
        client, token_endpoint_auth_method=TokenEndpointAuthMethod.CLIENT_SECRET_POST
    )
    assert await _error(s, secretive, _form()) == "unauthorized_client"


# --- audience (FR-004a, RFC 8707) ------------------------------------------------------------


@pytest.mark.smart("RFC8707-01")
async def test_resource_and_aud_select_the_endpoint() -> None:
    s = _setup()
    client = await s.client(backend_draft(client_id="b", allowed_audiences=()))
    for form in (
        _form(resource=R5),
        _form(aud=R5),
        _form(resource=R5 + "/", aud=R5.upper().replace("/R5", "/r5")),
    ):
        await s.grant.handle(form, client)
    assert {r.aud for r in s.sessions.store.access_tokens.values()} == {R5}


async def test_audience_errors() -> None:
    s = _setup()
    many = await s.client(backend_draft(client_id="many", allowed_audiences=()))
    one = await s.client(backend_draft(client_id="one"))
    assert await _error(s, many, _form()) == "invalid_request"
    assert await _error(s, many, _form(resource=R4, aud=R5)) == "invalid_request"
    assert await _error(s, one, _form(resource=R5)) == "invalid_target"
    assert await _error(s, one, _form(resource="https://other.example.org/fhir")) == (
        "invalid_target"
    )
    assert await _error(s, one, _form(resource="/r4")) == "invalid_target"


@pytest.mark.smart("RFC8707-02")
async def test_endpoint_without_asymmetric_clients_is_not_a_target() -> None:
    settings = registry_settings(
        endpoints=(
            FhirEndpointSettings(base_url=R4),
            FhirEndpointSettings(
                base_url=R5,
                fhir_version=FhirVersion.R5,
                capabilities=frozenset({"client-public", "launch-standalone"}),
            ),
        )
    )
    s = _setup(settings)
    # Registered while R5 still accepted asymmetric clients.
    client = await _setup().client(backend_draft(client_id="b", allowed_audiences=()))
    assert await _error(s, client, _form(resource=R5)) == "invalid_target"
    issued = await s.grant.handle(_form(), client)
    assert issued.scope == "system/Observation.rs"


# --- scopes (FR-003, FR-004) -----------------------------------------------------------------


@pytest.mark.smart("SMART-BACKEND-10")
async def test_scope_is_required() -> None:
    s = _setup()
    client = await s.client(backend_draft(client_id="b"))
    assert await _error(s, client, {"grant_type": "client_credentials"}) == "invalid_scope"
    assert await _error(s, client, _form(scope="  ")) == "invalid_scope"


async def test_lenient_narrows_and_strict_rejects() -> None:
    lenient = _setup()
    client = await lenient.client(backend_draft(client_id="b"))
    issued = await lenient.grant.handle(_form(scope="system/*.rs"), client)
    assert set(issued.scope.split()) == {"system/Observation.rs", "system/Patient.rs"}
    strict = _setup(policy=NegotiationPolicy.STRICT)
    assert await _error(strict, client, _form(scope="system/*.rs")) == "invalid_scope"
    exact = await strict.grant.handle(_form(scope="system/Observation.rs"), client)
    assert exact.scope == "system/Observation.rs"
    malformed = _form(scope="system/Observation.rs not/a/scope!")
    assert await _error(strict, client, malformed) == "invalid_scope"


async def test_nothing_grantable_is_invalid_scope() -> None:
    s = _setup()
    client = await s.client(backend_draft(client_id="b"))
    assert await _error(s, client, _form(scope="system/Encounter.rs")) == "invalid_scope"
    assert await _error(s, client, _form(scope="not a scope!")) == "invalid_scope"


@pytest.mark.smart("SMART-BACKEND-11")
async def test_launch_identity_refresh_and_user_scopes_are_never_granted() -> None:
    settings = registry_settings(allow_non_system_scopes_for_backend=True)
    lenient = _setup(settings)
    rich = backend_draft(
        client_id="rich",
        scope="system/Observation.rs patient/Observation.rs user/Patient.rs launch "
        "launch/patient openid fhirUser profile offline_access online_access",
    )
    client = await lenient.client(rich)
    requested = rich.scope
    issued = await lenient.grant.handle(_form(scope=requested), client)
    assert set(issued.scope.split()) == {
        "system/Observation.rs",
        "patient/Observation.rs",
        "user/Patient.rs",
    }
    strict = _setup(settings, NegotiationPolicy.STRICT)
    for extra in ("launch", "launch/patient", "openid", "fhirUser", "profile", "offline_access"):
        form = _form(scope=f"system/Observation.rs {extra}")
        assert await _error(strict, client, form) == "invalid_scope", extra


async def test_patient_and_user_scopes_need_the_opt_in() -> None:
    opted_in = registry_settings(allow_non_system_scopes_for_backend=True)
    s = _setup(opted_in)
    client = await s.client(backend_draft(client_id="b", scope="patient/Observation.rs"))
    issued = await s.grant.handle(_form(scope="patient/Observation.rs"), client)
    assert issued.scope == "patient/Observation.rs"
    default = _setup()
    assert await _error(default, client, _form(scope="patient/Observation.rs")) == ("invalid_scope")


async def test_scopes_are_negotiated_against_the_chosen_endpoint() -> None:
    settings = registry_settings(
        endpoints=(
            FhirEndpointSettings(base_url=R4, scopes_supported=parse_scopes("system/Patient.rs")),
            FhirEndpointSettings(base_url=R5, fhir_version=FhirVersion.R5),
        )
    )
    s = _setup(settings)
    client = await s.client(backend_draft(client_id="b", allowed_audiences=()))
    issued = await s.grant.handle(
        _form(scope="system/Observation.rs system/Patient.rs", resource=R4), client
    )
    assert issued.scope == "system/Patient.rs"
    both = await s.grant.handle(
        _form(scope="system/Observation.rs system/Patient.rs", resource=R5), client
    )
    assert set(both.scope.split()) == {"system/Observation.rs", "system/Patient.rs"}


# --- dispatch ----------------------------------------------------------------------------------


async def test_grant_handler_dispatch() -> None:
    s = _setup()
    client = await s.client(backend_draft(client_id="b"))
    tokens = TokenService(settings=s.settings, keys=KEYS, sessions=s.sessions)
    without = GrantHandler(authz=None, tokens=tokens)  # type: ignore[arg-type]
    with pytest.raises(TokenEndpointError) as caught:
        await without.handle(_form(), client)
    assert caught.value.error == "unsupported_grant_type"
    wired = GrantHandler(authz=None, tokens=tokens, client_credentials=s.grant)  # type: ignore[arg-type]
    issued = await wired.handle(_form(), client)
    assert issued.scope == "system/Observation.rs"
