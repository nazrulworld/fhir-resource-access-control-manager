from __future__ import annotations

import logging
from datetime import timedelta

import pytest

from fracm.clients import (
    Argon2idHasher,
    ClientConflictError,
    ClientEvent,
    ClientEventListener,
    ClientEventType,
    ClientNotFound,
    ClientService,
    ClientStatus,
    ClientType,
    ClientUnavailable,
    ClientValidationCode,
    ClientValidationError,
    InMemorySessionProvider,
    InvalidCursorError,
    RegistrationOrigin,
    TokenEndpointAuthMethod,
)
from fracm.scopes import negotiate
from tests.support.clients import (
    FakeClock,
    RecordingListener,
    make_service,
    public_draft,
    registry_settings,
)
from tests.support.keys import public_jwk, rsa_key

pytestmark = pytest.mark.anyio


async def test_create_public_client_and_events() -> None:
    listener = RecordingListener()
    service = make_service(listener=listener)
    client, secret = await service.create(public_draft(), actor="admin")
    assert secret is None
    assert client.token_endpoint_auth_method is TokenEndpointAuthMethod.NONE
    assert await service.get(client.client_id) == client
    assert [e.type for e in listener.events] == [ClientEventType.CREATED]
    assert listener.events[0].actor == "admin"
    assert negotiate("patient/*.rs", allowed=client.allowed_scopes).scope_string == "patient/*.rs"


async def test_symmetric_secret_returned_once_and_verifies() -> None:
    sessions = InMemorySessionProvider()
    service = make_service(sessions=sessions)
    client, issued = await service.create(
        public_draft(client_type=ClientType.CONFIDENTIAL_SYMMETRIC), actor=None
    )
    assert issued is not None
    assert issued.expires_at is None
    stored = sessions.store.secrets[client.client_id]
    assert issued.value.reveal() not in stored.verifier
    assert stored.verifier.startswith("$argon2id$")
    assert await service.verify_secret(client.client_id, issued.value.reveal())
    assert not await service.verify_secret(client.client_id, "wrong")
    assert not await service.verify_secret("unknown", "wrong")


async def test_secret_lifetime_and_expiry() -> None:
    clock = FakeClock()
    service = make_service(clock=clock)
    client, issued = await service.create(
        public_draft(client_type=ClientType.CONFIDENTIAL_SYMMETRIC),
        actor=None,
        secret_lifetime=timedelta(hours=1),
    )
    assert issued is not None
    assert client.secret_expires_at == clock.now() + timedelta(hours=1)
    clock.advance(hours=2)
    assert not await service.verify_secret(client.client_id, issued.value.reveal())


async def test_asymmetric_and_rejections() -> None:
    service = make_service()
    client, _ = await service.create(
        public_draft(
            client_type=ClientType.CONFIDENTIAL_ASYMMETRIC,
            jwks=None,
            jwks_uri="https://keys.example.org/jwks.json",
        ),
        actor=None,
    )
    assert client.token_endpoint_auth_method is TokenEndpointAuthMethod.PRIVATE_KEY_JWT
    with pytest.raises(ClientValidationError) as info:
        await service.create(
            public_draft(
                client_type=ClientType.CONFIDENTIAL_ASYMMETRIC,
                jwks={"keys": [{**public_jwk(rsa_key()), "d": "AAAA"}]},
            ),
            actor=None,
        )
    assert info.value.issues[0].code is ClientValidationCode.PRIVATE_KEY_MATERIAL
    with pytest.raises(ClientValidationError):
        await service.create(
            public_draft(
                client_type=ClientType.CONFIDENTIAL_SYMMETRIC,
                grant_types=("client_credentials",),
                redirect_uris=(),
            ),
            actor=None,
        )


async def test_rotation_with_and_without_grace() -> None:
    clock = FakeClock()
    listener = RecordingListener()
    service = make_service(clock=clock, listener=listener)
    client, first = await service.create(
        public_draft(client_type=ClientType.CONFIDENTIAL_SYMMETRIC), actor=None
    )
    assert first is not None
    second = await service.rotate_secret(
        client.client_id, grace_period=timedelta(minutes=10), actor="ops"
    )
    assert await service.verify_secret(client.client_id, second.value.reveal())
    assert await service.verify_secret(client.client_id, first.value.reveal())
    clock.advance(minutes=11)
    assert not await service.verify_secret(client.client_id, first.value.reveal())
    third = await service.rotate_secret(client.client_id, actor="ops")
    assert not await service.verify_secret(client.client_id, second.value.reveal())
    assert await service.verify_secret(client.client_id, third.value.reveal())
    assert (await service.get(client.client_id)).version == 3
    rotated = [e for e in listener.events if e.type is ClientEventType.SECRET_ROTATED]
    assert len(rotated) == 2
    assert all("secret" in e.changed_fields for e in rotated)
    public, _ = await service.create(public_draft(), actor=None)
    with pytest.raises(ClientValidationError):
        await service.rotate_secret(public.client_id, actor=None)


async def test_rehash_on_verify() -> None:
    sessions = InMemorySessionProvider()
    old = make_service(sessions=sessions)
    client, issued = await old.create(
        public_draft(client_type=ClientType.CONFIDENTIAL_SYMMETRIC), actor=None
    )
    assert issued is not None
    before = sessions.store.secrets[client.client_id].verifier
    new = ClientService(
        settings=old.settings,
        sessions=sessions,
        hasher=Argon2idHasher(memory_cost=2048, iterations=1),
        clock=FakeClock(),
    )
    assert await new.verify_secret(client.client_id, issued.value.reveal())
    after = sessions.store.secrets[client.client_id].verifier
    assert after != before
    assert "m=2048" in after
    assert await new.verify_secret(client.client_id, issued.value.reveal())


async def test_get_active_is_uniform() -> None:
    service = make_service()
    client, _ = await service.create(public_draft(), actor=None)
    assert await service.get_active(client.client_id) == client
    await service.set_status(client.client_id, ClientStatus.DISABLED, actor=None)
    with pytest.raises(ClientUnavailable):
        await service.get_active(client.client_id)
    assert not await service.verify_secret(client.client_id, "x")
    with pytest.raises(ClientUnavailable):
        await service.get_active("unknown")
    await service.delete(client.client_id, actor=None)
    with pytest.raises(ClientUnavailable):
        await service.get_active(client.client_id)
    with pytest.raises(ClientNotFound):
        await service.get(client.client_id)
    with pytest.raises(ClientNotFound):
        await service.delete(client.client_id, actor=None)


async def test_status_changes_and_events() -> None:
    listener = RecordingListener()
    service = make_service(listener=listener)
    client, _ = await service.create(public_draft(), actor=None)
    same = await service.set_status(client.client_id, ClientStatus.ACTIVE, actor=None)
    assert same.version == 1
    disabled = await service.set_status(client.client_id, ClientStatus.DISABLED, actor="a")
    enabled = await service.set_status(client.client_id, ClientStatus.ACTIVE, actor="a")
    assert (disabled.version, enabled.version) == (2, 3)
    await service.delete(client.client_id, actor="a")
    assert [e.type for e in listener.events] == [
        ClientEventType.CREATED,
        ClientEventType.DISABLED,
        ClientEventType.ENABLED,
        ClientEventType.DELETED,
    ]


async def test_replace_and_patch_with_concurrency() -> None:
    listener = RecordingListener()
    service = make_service(listener=listener)
    client, _ = await service.create(public_draft(), actor=None)
    updated = await service.replace(
        client.client_id,
        public_draft(client_name="New name"),
        expected_version=1,
        actor="a",
    )
    assert updated.client_name == "New name"
    assert updated.version == 2
    assert updated.created_at == client.created_at
    assert listener.events[-1].changed_fields == {"client_name"}
    with pytest.raises(ClientConflictError):
        await service.replace(client.client_id, public_draft(), expected_version=1, actor=None)
    patched = await service.patch(
        client.client_id,
        {"client_name": None, "logo_uri": "https://app.example.org/l.png"},
        expected_version=2,
        actor=None,
    )
    assert patched.client_name is None
    assert patched.metadata["logo_uri"] == "https://app.example.org/l.png"
    assert patched.version == 3
    with pytest.raises(ClientValidationError) as info:
        await service.replace(
            client.client_id,
            public_draft(client_type=ClientType.CONFIDENTIAL_SYMMETRIC),
            expected_version=3,
            actor=None,
        )
    assert info.value.issues[0].code is ClientValidationCode.CLIENT_TYPE_IMMUTABLE
    with pytest.raises(ClientNotFound):
        await service.replace("nope", public_draft(), expected_version=1, actor=None)


async def test_list_pagination() -> None:
    clock = FakeClock()
    service = make_service(clock=clock)
    ids: list[str] = []
    for _ in range(5):
        client, _ = await service.create(public_draft(), actor=None)
        ids.append(client.client_id)
        clock.advance(seconds=1)
    page = await service.list(limit=2)
    collected = list(page.items)
    while page.next_cursor:
        page = await service.list(limit=2, cursor=page.next_cursor)
        collected.extend(page.items)
    assert [c.client_id for c in collected] == ids
    assert (await service.list(limit=10)).next_cursor is None
    assert len((await service.list(limit=0)).items) == 1
    with pytest.raises(InvalidCursorError):
        await service.list(cursor="!!!not-base64")
    with pytest.raises(InvalidCursorError):
        await service.list(cursor="bm90LWpzb24")


async def test_failing_listener_does_not_undo_the_write(caplog: pytest.LogCaptureFixture) -> None:
    class Boom:
        async def on_event(self, event: ClientEvent) -> None:
            raise RuntimeError("listener failed")

    errors: list[Exception] = []

    def record(listener: ClientEventListener, event: ClientEvent, error: Exception) -> None:
        del listener, event
        errors.append(error)

    service = ClientService(
        settings=registry_settings(),
        sessions=InMemorySessionProvider(),
        events=[Boom()],
        on_listener_error=record,
    )
    client, _ = await service.create(public_draft(), actor=None)
    assert await service.get(client.client_id) == client
    assert len(errors) == 1

    default = ClientService(
        settings=registry_settings(), sessions=InMemorySessionProvider(), events=[Boom()]
    )
    with caplog.at_level(logging.WARNING, logger="fracm.clients"):
        await default.create(public_draft(), actor=None)
    assert "RuntimeError" in caplog.text


async def test_events_never_on_failure() -> None:
    listener = RecordingListener()
    service = make_service(listener=listener)
    with pytest.raises(ClientValidationError):
        await service.create(public_draft(redirect_uris=()), actor=None)
    assert listener.events == []


async def test_join_external_unit_of_work() -> None:
    sessions = InMemorySessionProvider()
    listener = RecordingListener()
    service = make_service(sessions=sessions, listener=listener)
    async with sessions() as uow:
        client, _ = await service.create(
            public_draft(), actor=None, origin=RegistrationOrigin.DYNAMIC, uow=uow
        )
        replaced = await service.replace(
            client.client_id, public_draft(client_name="x"), expected_version=1, actor=None, uow=uow
        )
    assert listener.events == []
    await service.emit_created(client, actor="dyn")
    await service.emit_deleted(replaced, actor="dyn")
    assert [(e.type, e.origin) for e in listener.events] == [
        (ClientEventType.CREATED, RegistrationOrigin.DYNAMIC),
        (ClientEventType.DELETED, RegistrationOrigin.DYNAMIC),
    ]
    assert (await service.get(client.client_id)).client_name == "x"
