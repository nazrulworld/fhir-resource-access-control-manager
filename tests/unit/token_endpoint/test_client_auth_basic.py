"""Client authentication: none, client_secret_basic and client_secret_post (RFC 6749 §2.3)."""

from __future__ import annotations

import base64
from urllib.parse import quote_plus

import pytest

from fracm.authz import InvalidClient, TokenEndpointError
from fracm.clients import ClientService, ClientStatus, ClientType
from fracm.oauth import TokenEndpointAuthMethod
from fracm.token_endpoint import ClientAuthenticator
from tests.support.clients import make_service, public_draft, registry_settings
from tests.support.keys import ec_key, public_jwks

pytestmark = pytest.mark.anyio


def basic(client_id: str, secret: str) -> str:
    raw = f"{quote_plus(client_id)}:{quote_plus(secret)}".encode()
    return "Basic " + base64.b64encode(raw).decode()


class Clients:
    def __init__(self, service: ClientService, secrets: dict[str, str]) -> None:
        self.service = service
        self.secrets = secrets


@pytest.fixture
async def clients() -> Clients:
    service = make_service(registry_settings(extra_auth_methods=("client_secret_post",)))
    await service.create(public_draft(client_id="pub"), actor=None)
    secrets: dict[str, str] = {}
    for client_id, method in [
        ("basic-app", TokenEndpointAuthMethod.CLIENT_SECRET_BASIC),
        ("post", TokenEndpointAuthMethod.CLIENT_SECRET_POST),
    ]:
        _, issued = await service.create(
            public_draft(
                client_id=client_id,
                client_type=ClientType.CONFIDENTIAL_SYMMETRIC,
                token_endpoint_auth_method=method,
            ),
            actor=None,
        )
        assert issued is not None
        secrets[client_id] = issued.value.reveal()
    await service.create(
        public_draft(
            client_id="jwt",
            client_type=ClientType.CONFIDENTIAL_ASYMMETRIC,
            jwks=public_jwks(ec_key()),
        ),
        actor=None,
    )
    return Clients(service, secrets)


async def test_none(clients: Clients) -> None:
    auth = ClientAuthenticator(clients=clients.service)
    assert (await auth.authenticate({"client_id": "pub"})).client_id == "pub"


async def test_basic_with_form_encoded_credentials(clients: Clients) -> None:
    auth = ClientAuthenticator(clients=clients.service)
    header = basic("basic-app", clients.secrets["basic-app"])
    assert (await auth.authenticate({}, header)).client_id == "basic-app"
    same = await auth.authenticate({"client_id": "basic-app"}, header)
    assert same.client_id == "basic-app"


@pytest.mark.parametrize(
    "header",
    [
        basic("basic-app", "wrong"),
        "Basic !!!",
        "Basic " + base64.b64encode(b"no-colon").decode(),
        "Basic " + base64.b64encode(b":secret").decode(),
        "Basic " + base64.b64encode(b"\xff:x").decode(),
        basic("nobody", "x"),
    ],
)
async def test_basic_failures_challenge(clients: Clients, header: str) -> None:
    auth = ClientAuthenticator(clients=clients.service)
    with pytest.raises(InvalidClient) as info:
        await auth.authenticate({}, header)
    assert info.value.basic
    assert info.value.status == 401


async def test_post(clients: Clients) -> None:
    auth = ClientAuthenticator(clients=clients.service)
    form = {"client_id": "post", "client_secret": clients.secrets["post"]}
    assert (await auth.authenticate(form)).client_id == "post"
    with pytest.raises(InvalidClient) as info:
        await auth.authenticate({"client_id": "post", "client_secret": "wrong"})
    assert not info.value.basic


@pytest.mark.parametrize(
    ("form", "header"),
    [
        ({"client_id": "post"}, None),  # registered for post, presented none
        ({"client_id": "pub", "client_secret": "x"}, None),  # public client with a secret
        ({}, "basic-post"),  # post client using basic
        ({}, None),  # no client_id at all
    ],
)
async def test_method_mismatch_is_invalid_client(
    clients: Clients, form: dict[str, str], header: str | None
) -> None:
    auth = ClientAuthenticator(clients=clients.service)
    authorization = basic("post", clients.secrets["post"]) if header == "basic-post" else None
    with pytest.raises(InvalidClient):
        await auth.authenticate(form, authorization)


async def test_two_methods_is_invalid_request(clients: Clients) -> None:
    auth = ClientAuthenticator(clients=clients.service)
    header = basic("basic-app", clients.secrets["basic-app"])
    for form in (
        {"client_secret": "x"},
        {"client_assertion": "a"},
    ):
        with pytest.raises(TokenEndpointError) as info:
            await auth.authenticate(form, header)
        assert info.value.error == "invalid_request"
    with pytest.raises(TokenEndpointError, match="does not match"):
        await auth.authenticate({"client_id": "pub"}, header)


async def test_disabled_client(clients: Clients) -> None:
    await clients.service.set_status("pub", ClientStatus.DISABLED, actor=None)
    auth = ClientAuthenticator(clients=clients.service)
    with pytest.raises(InvalidClient):
        await auth.authenticate({"client_id": "pub"})


class FakeAssertions:
    def __init__(self, service: ClientService, client_id: str) -> None:
        self.service = service
        self.client_id = client_id

    async def verify(self, assertion: str, *, assertion_type: str | None) -> object:
        del assertion, assertion_type
        return await self.service.get(self.client_id)


async def test_private_key_jwt_dispatch(clients: Clients) -> None:
    form = {"client_assertion_type": "x", "client_assertion": "a.b.c"}
    without = ClientAuthenticator(clients=clients.service)
    with pytest.raises(InvalidClient, match="not available"):
        await without.authenticate(form)
    auth = ClientAuthenticator(
        clients=clients.service,
        assertions=FakeAssertions(clients.service, "jwt"),  # type: ignore[arg-type]
    )
    assert (await auth.authenticate(form)).client_id == "jwt"
    with pytest.raises(TokenEndpointError, match="does not match"):
        await auth.authenticate({**form, "client_id": "pub"})
    with pytest.raises(InvalidClient, match="not available"):
        await auth.authenticate({"client_assertion_type": "x"})
    wrong = ClientAuthenticator(
        clients=clients.service,
        assertions=FakeAssertions(clients.service, "pub"),  # type: ignore[arg-type]
    )
    with pytest.raises(InvalidClient, match="registered"):
        await wrong.authenticate(form)
