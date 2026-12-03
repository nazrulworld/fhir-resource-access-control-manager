"""Authorization request validation (research R10 steps 1 to 4)."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from fracm.authz.errors import AuthorizationError
from fracm.authz.request import AuthorizationRequest, parse_authorization_request
from fracm.clients import ClientStatus
from fracm.oauth import GrantType
from tests.support.clients import R4, R5, REDIRECT, make_service, public_draft, registry_settings

if TYPE_CHECKING:
    from fracm.clients import ClientService

pytestmark = pytest.mark.anyio
CHALLENGE = "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"
SETTINGS = registry_settings()


def base(**overrides: str | None) -> list[tuple[str, str]]:
    values: dict[str, str | None] = {
        "response_type": "code",
        "client_id": "app",
        "redirect_uri": REDIRECT,
        "state": "xyz",
        "aud": R4,
        "scope": "launch/patient patient/*.rs openid",
        "code_challenge": CHALLENGE,
        "code_challenge_method": "S256",
    }
    values.update(overrides)
    return [(k, v) for k, v in values.items() if v is not None]


@pytest.fixture
async def clients() -> ClientService:
    service = make_service()
    await service.create(public_draft(client_id="app"), actor=None)
    await service.create(
        public_draft(
            client_id="two-uris",
            redirect_uris=(REDIRECT, "https://app.example.org/other"),
            allowed_audiences=(R5,),
        ),
        actor=None,
    )
    await service.create(
        public_draft(client_id="cc-only", grant_types=(GrantType.AUTHORIZATION_CODE,)),
        actor=None,
    )
    await service.create(public_draft(client_id="off"), actor=None)
    await service.set_status("off", ClientStatus.DISABLED, actor=None)
    return service


async def parse(
    clients: ClientService, params: list[tuple[str, str]], body_size: int = 0
) -> AuthorizationRequest:
    request, _ = await parse_authorization_request(
        params, settings=SETTINGS, clients=clients, body_size=body_size
    )
    return request


async def test_valid_request(clients: ClientService) -> None:
    request = await parse(
        clients,
        base(
            aud=R4 + "/",
            nonce="n",
            prompt="login consent",
            max_age="0",
            login_hint="alice",
            ui_locales="da en",
        ),
    )
    assert request.aud == R4
    assert request.prompt == frozenset({"login", "consent"})
    assert request.max_age == 0
    assert request.login_hint == "alice"
    assert AuthorizationRequest.from_json(request.to_json()) == request


async def test_redirect_uri_may_be_omitted_with_one_registered(clients: ClientService) -> None:
    assert (await parse(clients, base(redirect_uri=None))).redirect_uri == REDIRECT


async def test_resource_instead_of_aud(clients: ClientService) -> None:
    assert (await parse(clients, base(aud=None, resource=R4))).aud == R4
    assert (await parse(clients, base(resource=R4 + "/"))).aud == R4


async def test_launch_parameter_with_launch_scope(clients: ClientService) -> None:
    request = await parse(clients, base(scope="launch patient/*.rs", launch="abc"))
    assert request.launch == "abc"


PAGE_ERRORS = [
    ("duplicate", [*base(), ("state", "again")], 400),
    ("no client", base(client_id=None), 400),
    ("unknown client", base(client_id="nobody"), 400),
    ("disabled client", base(client_id="off"), 400),
    ("unregistered redirect", base(redirect_uri="https://evil.example.org/cb"), 400),
    ("omitted redirect, several registered", base(client_id="two-uris", redirect_uri=None), 400),
    ("long value", base(state="x" * 2049), 400),
]


@pytest.mark.smart("SMART-LAUNCH-04")
@pytest.mark.parametrize(("case", "params", "status"), PAGE_ERRORS, ids=[c[0] for c in PAGE_ERRORS])
async def test_untrusted_errors_never_redirect(
    clients: ClientService, case: str, params: list[tuple[str, str]], status: int
) -> None:
    with pytest.raises(AuthorizationError) as info:
        await parse(clients, params)
    assert not info.value.redirectable
    assert info.value.redirect_uri is None
    assert info.value.status == status
    assert info.value.error == "invalid_request", case


async def test_oversized_body_is_413(clients: ClientService) -> None:
    with pytest.raises(AuthorizationError) as info:
        await parse(clients, base(), body_size=32 * 1024 + 1)
    assert (info.value.status, info.value.redirectable) == (413, False)
    assert await parse(clients, base(), body_size=32 * 1024)


REDIRECT_ERRORS = [
    ("no response_type", base(response_type=None), "invalid_request"),
    ("token response_type", base(response_type="token"), "unsupported_response_type"),
    ("fragment mode", base(response_mode="fragment"), "invalid_request"),
    ("no state", base(state=None), "invalid_request"),
    ("empty state", base(state=""), "invalid_request"),
    ("no challenge", base(code_challenge=None), "invalid_request"),
    ("no method", base(code_challenge_method=None), "invalid_request"),
    ("plain", base(code_challenge_method="plain"), "invalid_request"),
    ("bad challenge", base(code_challenge="short"), "invalid_request"),
    ("no aud", base(aud=None), "invalid_request"),
    ("unknown aud", base(aud="https://other.example.org/fhir"), "invalid_request"),
    ("aud not allowed", base(client_id="two-uris", aud=R4), "invalid_request"),
    ("resource mismatch", base(resource=R5), "invalid_request"),
    ("no scope", base(scope=None), "invalid_request"),
    ("blank scope", base(scope="  "), "invalid_request"),
    ("launch without scope", base(launch="abc"), "invalid_request"),
    ("launch scope without launch", base(scope="launch openid"), "invalid_request"),
    ("long nonce", base(nonce="n" * 257), "invalid_request"),
    ("unknown prompt", base(prompt="later"), "invalid_request"),
    ("prompt none with login", base(prompt="none login"), "invalid_request"),
    ("negative max_age", base(max_age="-1"), "invalid_request"),
    ("text max_age", base(max_age="soon"), "invalid_request"),
]


@pytest.mark.smart("SMART-LAUNCH-02")
@pytest.mark.parametrize(
    ("case", "params", "error"), REDIRECT_ERRORS, ids=[c[0] for c in REDIRECT_ERRORS]
)
async def test_trusted_errors_redirect_with_state(
    clients: ClientService, case: str, params: list[tuple[str, str]], error: str
) -> None:
    with pytest.raises(AuthorizationError) as info:
        await parse(clients, params)
    assert info.value.redirectable, case
    assert info.value.error == error
    assert info.value.redirect_uri is not None
    expected_state = dict(params).get("state")
    assert info.value.state == expected_state


async def test_unauthorized_client(clients: ClientService) -> None:
    from dataclasses import replace  # noqa: PLC0415

    client = await clients.get("cc-only")
    async with clients.sessions() as uow:
        await uow.clients.update(
            replace(client, grant_types=frozenset({GrantType.REFRESH_TOKEN}), version=2),
            expected_version=client.version,
        )
    with pytest.raises(AuthorizationError) as info:
        await parse(clients, base(client_id="cc-only"))
    assert info.value.error == "unauthorized_client"
    assert info.value.redirectable


@pytest.mark.smart("SMART-LAUNCH-01")
async def test_get_and_post_are_identical(clients: ClientService) -> None:
    query = await parse(clients, base())
    form = await parse(clients, base(), body_size=400)
    assert query == form
