from __future__ import annotations

from datetime import timedelta

import pytest

from fracm.authz import (
    AuthenticatedUser,
    IssuedLaunch,
    LaunchContext,
    LaunchError,
    LaunchService,
    SameUserLaunchAuthorizer,
)
from fracm.clients import ClientUnavailable, token_digest
from tests.support.authz import Harness, make_harness

pytestmark = pytest.mark.anyio
CONTEXT = LaunchContext(patient="123", encounter="456")


class Deny:
    async def authorize(self, **_: object) -> bool:
        return False


@pytest.fixture
async def h() -> Harness:
    return await make_harness()


def service(h: Harness) -> LaunchService:
    return h.authz.launches


def user(h: Harness, user_id: str = "alice") -> AuthenticatedUser:
    return AuthenticatedUser(user_id, h.clock.now(), user_id)


async def consume(h: Harness, issued: IssuedLaunch, **kwargs: object) -> LaunchContext:
    options: dict[str, object] = {
        "client_id": "app",
        "user": user(h),
        "authorizer": SameUserLaunchAuthorizer(),
    }
    options.update(kwargs)
    return await service(h).consume(issued.value, **options)  # type: ignore[arg-type]


async def test_create_stores_only_a_digest_and_expires_in_5_minutes(h: Harness) -> None:
    issued = await service(h).create("app", CONTEXT, user_id="alice")
    assert issued.expires_at == h.clock.now() + timedelta(minutes=5)
    assert issued.value not in repr(issued)
    async with h.storage() as uow:
        result = await uow.launches.consume_atomic(token_digest(issued.value), h.clock.now())
    assert result.record is not None
    assert result.record.user_id == "alice"
    custom = await service(h).create("app", CONTEXT, ttl=timedelta(seconds=30))
    assert custom.expires_at == h.clock.now() + timedelta(seconds=30)


async def test_create_requires_an_active_client(h: Harness) -> None:
    with pytest.raises(ClientUnavailable):
        await service(h).create("nobody", CONTEXT)


@pytest.mark.smart("SMART-LAUNCH-09")
async def test_consume_once(h: Harness) -> None:
    issued = await service(h).create("app", CONTEXT)
    assert await consume(h, issued) == CONTEXT
    with pytest.raises(LaunchError) as info:
        await consume(h, issued)
    assert info.value.error == "invalid_request"


async def test_expired_unknown_and_wrong_client(h: Harness) -> None:
    expired = await service(h).create("app", CONTEXT)
    h.clock.advance(minutes=6)
    other = await service(h).create("app", CONTEXT)
    for issued, kwargs in [
        (expired, {}),
        (IssuedLaunch("unknown", h.clock.now()), {}),
        (other, {"client_id": "someone-else"}),
    ]:
        with pytest.raises(LaunchError, match="invalid, expired or already used"):
            await consume(h, issued, **kwargs)


async def test_user_binding_and_authorizer(h: Harness) -> None:
    bound = await service(h).create("app", CONTEXT, user_id="alice")
    with pytest.raises(LaunchError) as info:
        await consume(h, bound, user=user(h, "mallory"))
    assert info.value.error == "access_denied"
    unbound = await service(h).create("app", CONTEXT)
    with pytest.raises(LaunchError, match="may not use"):
        await consume(h, unbound, authorizer=Deny())
