"""The built-in key provider: RSA keys encrypted at rest, rotated with pre-publishing (R4).

Key states::

    next ──rotate──▶ active ──rotate──▶ retiring ──retire_after passes──▶ retired

``next`` is published before it signs anything, so resource servers that cache the JWKS already
know it when it becomes active. ``retiring`` stays published until every token it signed has
expired. Rotation runs under a storage lock, so several instances never rotate at once.

All CPU-heavy work (RSA generation, decryption and signing) runs in worker threads
(Constitution V).
"""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
from typing import TYPE_CHECKING, Final, cast

import anyio
import anyio.to_thread
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from joserfc.jwk import RSAKey

from fracm.config import TokenSettings
from fracm.keys.crypto import jwk_thumbprint, unwrap_private_key, wrap_private_key
from fracm.keys.errors import KeyProviderError
from fracm.keys.provider import PublicJwk, SigningKey
from fracm.keys.static import public_jwk
from fracm.storage.ports import SystemClock
from fracm.storage.records import StoredSigningKey

if TYPE_CHECKING:
    from collections.abc import Sequence
    from datetime import datetime

    from pydantic import JsonValue

    from fracm.config import KeySettings
    from fracm.storage.ports import Clock, SessionProvider, UnitOfWork

__all__ = ["DatabaseKeyProvider"]

ALG: Final = "RS256"
CLOCK_SKEW: Final = timedelta(minutes=5)
_PUBLISHED: Final = ("next", "active", "retiring")


def generate_rsa_key(bits: int) -> tuple[RSAKey, bytes]:
    private = rsa.generate_private_key(public_exponent=65537, key_size=bits)
    der = private.private_bytes(
        serialization.Encoding.DER,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    return RSAKey.import_key(private), der


def _load(der: bytes) -> RSAKey:
    private = serialization.load_der_private_key(der, password=None)
    if not isinstance(private, rsa.RSAPrivateKey):
        msg = "a stored signing key is not an RSA key"
        raise KeyProviderError(msg)
    return RSAKey.import_key(private)


class DatabaseKeyProvider:
    """A :class:`~fracm.keys.KeyProvider` storing encrypted, rotating keys in fracm's storage.

    Call :meth:`ensure_current` at startup (it fails closed) and periodically.

    Args:
        settings: Master keys, RSA size and rotation interval.
        sessions: The storage.
        tokens: Token lifetimes, which decide how long a retiring key stays published.
        clock: The time source.
        refresh_interval: How often to notice rotations made by other instances.
    """

    def __init__(
        self,
        *,
        settings: KeySettings,
        sessions: SessionProvider,
        tokens: TokenSettings | None = None,
        clock: Clock | None = None,
        refresh_interval: timedelta = timedelta(seconds=60),
    ) -> None:
        self._settings = settings
        self._sessions = sessions
        self._clock = clock or SystemClock()
        token_settings = tokens or TokenSettings()
        lifetime = max(token_settings.access_token_lifetime, token_settings.id_token_lifetime)
        self._retire_grace = timedelta(seconds=lifetime) + CLOCK_SKEW
        self._refresh_interval = refresh_interval
        self._decrypted: dict[tuple[str, str], RSAKey] = {}
        self._signing: SigningKey | None = None
        self._public: list[PublicJwk] = []
        self._loaded_at: datetime | None = None
        self._lock = anyio.Lock()

    # --- public API ---------------------------------------------------------------------------

    async def ensure_current(self) -> None:
        """Create missing keys, retire expired ones, rotate when due, then load every key.

        Raises:
            KeyProviderError: If any published key cannot be decrypted (fail closed).
        """
        async with self._sessions() as uow:
            keys = await self._converge(uow)
        await self._install(keys)

    async def _converge(self, uow: UnitOfWork) -> list[StoredSigningKey]:
        """Retire, rotate and pre-publish under the rotation lock; return the key set."""
        await uow.signing_keys.lock_rotation()
        now = self._clock.now()
        keys = await self._retire_expired(uow, await uow.signing_keys.list(), now)
        active = self._only(keys, "active")
        due = active is not None and (
            (active.activated_at or active.created_at)
            + timedelta(seconds=self._settings.rotation_interval)
            <= now
        )
        if active is None or due:
            keys = await self._rotate(uow, keys, now)  # always leaves a ``next`` key
        if self._only(keys, "next") is None:
            keys = [*keys, await self._create(uow, "next", now)]
        return keys

    async def rotate(self) -> None:
        """Promote ``next`` to active, demote active to retiring and create a new ``next``."""
        async with self._sessions() as uow:
            await uow.signing_keys.lock_rotation()
            keys = await uow.signing_keys.list()
            keys = await self._rotate(uow, keys, self._clock.now())
        await self._install(keys)

    async def rewrap(self) -> int:
        """Re-encrypt every key under the active master key and return how many changed.

        After this, older master keys can be removed from the settings.
        """
        target = self._settings.active_master_key_id
        changed = 0
        async with self._sessions() as uow:
            await uow.signing_keys.lock_rotation()
            for key in await uow.signing_keys.list():
                if key.master_key_id == target or key.status == "retired":
                    continue
                der = await self._decrypt_der(key)
                nonce, ciphertext = wrap_private_key(
                    der,
                    master_key=self._settings.master_key(target),
                    kid=key.kid,
                    master_key_id=target,
                )
                await uow.signing_keys.update(
                    replace(
                        key,
                        encrypted_private_key=ciphertext,
                        nonce=nonce,
                        master_key_id=target,
                    )
                )
                changed += 1
        self._loaded_at = None
        return changed

    async def signing_key(self) -> SigningKey:
        """Return the active key, reloading if another instance may have rotated."""
        await self._refresh()
        if self._signing is None:
            msg = "no active signing key; call ensure_current() at startup"
            raise KeyProviderError(msg)
        return self._signing

    async def public_keys(self) -> Sequence[PublicJwk]:
        """Return the ``next``, ``active`` and ``retiring`` public keys."""
        await self._refresh()
        return list(self._public)

    # --- internals ----------------------------------------------------------------------------

    @staticmethod
    def _only(keys: Sequence[StoredSigningKey], status: str) -> StoredSigningKey | None:
        return next((k for k in keys if k.status == status), None)

    async def _retire_expired(
        self, uow: UnitOfWork, keys: list[StoredSigningKey], now: datetime
    ) -> list[StoredSigningKey]:
        result: list[StoredSigningKey] = []
        for key in keys:
            if (
                key.status == "retiring"
                and key.retire_after is not None
                and key.retire_after <= now
            ):
                key = replace(key, status="retired")  # noqa: PLW2901
                await uow.signing_keys.update(key)
            result.append(key)
        return result

    async def _rotate(
        self, uow: UnitOfWork, keys: list[StoredSigningKey], now: datetime
    ) -> list[StoredSigningKey]:
        # Demote the active key before promoting ``next``: the database allows exactly one
        # active key at any moment (a partial unique index).
        result: list[StoredSigningKey] = []
        for key in keys:
            if key.status == "active":
                key = replace(  # noqa: PLW2901
                    key, status="retiring", demoted_at=now, retire_after=now + self._retire_grace
                )
                await uow.signing_keys.update(key)
            result.append(key)
        promoted = False
        for index, key in enumerate(result):
            if key.status == "next" and not promoted:
                result[index] = replace(key, status="active", activated_at=now)
                await uow.signing_keys.update(result[index])
                promoted = True
        if not promoted:
            result.append(await self._create(uow, "active", now))
        result.append(await self._create(uow, "next", now))
        return result

    async def _create(self, uow: UnitOfWork, status: str, now: datetime) -> StoredSigningKey:
        key, der = await anyio.to_thread.run_sync(generate_rsa_key, self._settings.rsa_bits)
        bare = cast("dict[str, JsonValue]", dict(key.as_dict(private=False)))
        kid = jwk_thumbprint(bare)
        master_key_id = self._settings.active_master_key_id
        nonce, ciphertext = wrap_private_key(
            der,
            master_key=self._settings.master_key(master_key_id),
            kid=kid,
            master_key_id=master_key_id,
        )
        stored = StoredSigningKey(
            kid=kid,
            alg=ALG,
            status=status,  # type: ignore[arg-type]
            public_jwk=public_jwk(key, kid, ALG),
            encrypted_private_key=ciphertext,
            nonce=nonce,
            master_key_id=master_key_id,
            created_at=now,
            activated_at=now if status == "active" else None,
        )
        await uow.signing_keys.add(stored)
        self._decrypted[kid, master_key_id] = key
        return stored

    async def _decrypt_der(self, key: StoredSigningKey) -> bytes:
        try:
            master = self._settings.master_key(key.master_key_id)
        except KeyError as exc:
            msg = f"master key {key.master_key_id!r} for signing key {key.kid!r} is not configured"
            raise KeyProviderError(msg) from exc
        return await anyio.to_thread.run_sync(
            lambda: unwrap_private_key(
                key.encrypted_private_key,
                key.nonce,
                master_key=master,
                kid=key.kid,
                master_key_id=key.master_key_id,
            )
        )

    async def _install(self, keys: Sequence[StoredSigningKey]) -> None:
        """Decrypt every published key (fail closed) and swap in the new state."""
        published = [k for k in keys if k.status in _PUBLISHED]
        decrypted: dict[tuple[str, str], RSAKey] = {}
        for key in published:
            cache_key = (key.kid, key.master_key_id)
            cached = self._decrypted.get(cache_key)
            if cached is None:
                der = await self._decrypt_der(key)
                cached = await anyio.to_thread.run_sync(_load, der)
            decrypted[cache_key] = cached
        active = self._only(published, "active")
        self._decrypted = decrypted
        self._signing = (
            None
            if active is None
            else SigningKey(active.kid, active.alg, decrypted[active.kid, active.master_key_id])
        )
        order = {"next": 0, "active": 1, "retiring": 2}
        self._public = [
            dict(k.public_jwk) for k in sorted(published, key=lambda k: order[k.status])
        ]
        self._loaded_at = self._clock.now()

    async def _refresh(self) -> None:
        async with self._lock:
            now = self._clock.now()
            if self._loaded_at is not None and now - self._loaded_at < self._refresh_interval:
                return
            async with self._sessions() as uow:
                keys = await uow.signing_keys.list()
            await self._install(keys)
