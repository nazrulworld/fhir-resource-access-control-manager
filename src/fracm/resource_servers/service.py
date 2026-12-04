"""Registering resource servers and authenticating them (FR-008, FR-008a; research R9)."""

from __future__ import annotations

import hmac
from dataclasses import replace
from datetime import timedelta
from typing import TYPE_CHECKING, Final, Protocol

from fracm.clients.secrets import token_digest
from fracm.config.settings import normalize_base_url
from fracm.resource_servers.credentials import (
    generate_credential,
    generate_resource_server_id,
    parse_authorization,
)
from fracm.resource_servers.errors import (
    ResourceServerAuthenticationError,
    ResourceServerConflict,
    ResourceServerNotFound,
    ResourceServerValidationError,
)
from fracm.resource_servers.model import (
    IssuedCredential,
    ResourceServer,
    ResourceServerDraft,
    ResourceServerStatus,
)
from fracm.storage.errors import ResourceServerVersionConflict
from fracm.storage.ports import SystemClock
from fracm.storage.records import ResourceServerRecord

if TYPE_CHECKING:
    from datetime import datetime

    from fracm.config import AuthorizationServerSettings
    from fracm.storage.ports import Clock, SessionProvider, UnitOfWork

__all__ = ["DEFAULT_GRACE", "MAX_GRACE", "ResourceServerAuthenticator", "ResourceServerService"]

MAX_NAME: Final = 200
DEFAULT_GRACE: Final = timedelta(hours=24)
"""How long the previous credential keeps working after a rotation, by default."""
MAX_GRACE: Final = timedelta(days=30)
"""The longest grace period an administrator may choose for a credential rotation."""


class ResourceServerAuthenticator(Protocol):
    """Authenticates callers of the introspection endpoint (RFC 7662 §2.1)."""

    async def authenticate(self, authorization: str | None) -> ResourceServer:
        """Return the active resource server named by the ``Authorization`` header.

        Raises:
            ResourceServerAuthenticationError: For any failure, without saying why.
        """
        ...


class ResourceServerService:
    """The resource-server registry; a :class:`ResourceServerAuthenticator` (framework-free).

    Args:
        settings: The server settings; resource servers may serve only configured endpoints.
        sessions: The storage.
        clock: The time source.
    """

    def __init__(
        self,
        *,
        settings: AuthorizationServerSettings,
        sessions: SessionProvider,
        clock: Clock | None = None,
    ) -> None:
        self._known = frozenset(e.base_url for e in settings.endpoints)
        self._sessions = sessions
        self._clock = clock or SystemClock()

    # --- validation ------------------------------------------------------------------------

    @staticmethod
    def _name(name: str) -> str:
        cleaned = name.strip()
        if not 1 <= len(cleaned) <= MAX_NAME:
            msg = f"name must be 1-{MAX_NAME} characters"
            raise ResourceServerValidationError("invalid-name", msg)
        return cleaned

    def _urls(self, urls: frozenset[str]) -> frozenset[str]:
        if not urls:
            msg = "at least one FHIR base URL is required"
            raise ResourceServerValidationError("empty-fhir-base-urls", msg)
        normalised = frozenset(normalize_base_url(u) for u in urls)
        unknown = sorted(normalised - self._known)
        if unknown:
            msg = f"not a configured FHIR endpoint: {', '.join(unknown)}"
            raise ResourceServerValidationError("unknown-fhir-base-url", msg)
        return normalised

    # --- registry --------------------------------------------------------------------------

    async def register(self, draft: ResourceServerDraft) -> IssuedCredential:
        """Register a resource server and return its first credential (shown once).

        Raises:
            ResourceServerValidationError: If the name or the URLs are invalid.
        """
        now = self._clock.now()
        credential = generate_credential()
        record = ResourceServerRecord(
            id=generate_resource_server_id(),
            name=self._name(draft.name),
            fhir_base_urls=self._urls(draft.fhir_base_urls),
            status="active",
            credential_digest=token_digest(credential),
            created_at=now,
            updated_at=now,
            version=1,
        )
        async with self._sessions() as uow:
            await uow.resource_servers.add(record)
        return IssuedCredential(ResourceServer.from_record(record), credential)

    async def get(self, rs_id: str) -> ResourceServer:
        """Return a resource server. Raises :class:`ResourceServerNotFound`."""
        async with self._sessions() as uow:
            return ResourceServer.from_record(await self._record(uow, rs_id))

    async def list(self) -> list[ResourceServer]:
        """Return every resource server, oldest first."""
        async with self._sessions() as uow:
            return [ResourceServer.from_record(r) for r in await uow.resource_servers.list()]

    async def update(
        self,
        rs_id: str,
        *,
        name: str | None = None,
        fhir_base_urls: frozenset[str] | None = None,
        expected_version: int,
    ) -> ResourceServer:
        """Change the name or the FHIR base URLs.

        Raises:
            ResourceServerNotFound: If it does not exist.
            ResourceServerConflict: If it is not at ``expected_version``.
            ResourceServerValidationError: If a new value is invalid.
        """
        async with self._sessions() as uow:
            current = await self._record(uow, rs_id)
            changed = replace(
                current,
                name=current.name if name is None else self._name(name),
                fhir_base_urls=(
                    current.fhir_base_urls if fhir_base_urls is None else self._urls(fhir_base_urls)
                ),
            )
            saved = await self._save(uow, changed, expected_version)
        return ResourceServer.from_record(saved)

    async def rotate_credential(
        self, rs_id: str, *, grace: timedelta = DEFAULT_GRACE
    ) -> IssuedCredential:
        """Issue a new credential. The current one keeps working for ``grace``.

        A credential replaced earlier stops working at once.

        Raises:
            ResourceServerNotFound: If it does not exist.
            ResourceServerValidationError: ``invalid-grace`` outside 0 to 30 days.
        """
        if not timedelta(0) <= grace <= MAX_GRACE:
            msg = "grace must be between 0 and 30 days"
            raise ResourceServerValidationError("invalid-grace", msg)
        credential = generate_credential()
        now = self._clock.now()
        async with self._sessions() as uow:
            current = await self._record(uow, rs_id)
            keep_previous = grace > timedelta(0)
            rotated = replace(
                current,
                credential_digest=token_digest(credential),
                previous_digest=current.credential_digest if keep_previous else None,
                previous_valid_until=now + grace if keep_previous else None,
            )
            saved = await self._save(uow, rotated, current.version)
        return IssuedCredential(ResourceServer.from_record(saved), credential)

    async def set_status(self, rs_id: str, status: ResourceServerStatus) -> ResourceServer:
        """Enable or disable a resource server. Raises :class:`ResourceServerNotFound`."""
        async with self._sessions() as uow:
            current = await self._record(uow, rs_id)
            saved = await self._save(uow, replace(current, status=status.value), current.version)
        return ResourceServer.from_record(saved)

    async def delete(self, rs_id: str) -> None:
        """Delete a resource server; its credentials stop working at once."""
        async with self._sessions() as uow:
            deleted = await uow.resource_servers.delete(rs_id)
        if not deleted:
            raise ResourceServerNotFound(rs_id)

    # --- authentication --------------------------------------------------------------------

    async def authenticate(self, authorization: str | None) -> ResourceServer:
        """Authenticate a caller of the introspection endpoint (RFC 7662 §2.1).

        Accepts ``Basic base64(id:credential)`` and ``Bearer credential``. The previous
        credential is accepted only during its rotation grace.

        Raises:
            ResourceServerAuthenticationError: For any failure, without saying why.
        """
        presented = parse_authorization(authorization)
        if presented is None:
            raise ResourceServerAuthenticationError
        rs_id, credential = presented
        digest = token_digest(credential)
        async with self._sessions() as uow:
            record = await uow.resource_servers.find_by_digest(digest)
        now = self._clock.now()
        if (
            record is None
            or record.status != "active"
            or (rs_id is not None and not hmac.compare_digest(rs_id, record.id))
            or (record.credential_digest != digest and not _in_grace(record, now))
        ):
            raise ResourceServerAuthenticationError
        return ResourceServer.from_record(record)

    # --- helpers ---------------------------------------------------------------------------

    @staticmethod
    async def _record(uow: UnitOfWork, rs_id: str) -> ResourceServerRecord:
        record = await uow.resource_servers.get(rs_id)
        if record is None:
            raise ResourceServerNotFound(rs_id)
        return record

    async def _save(
        self, uow: UnitOfWork, record: ResourceServerRecord, expected_version: int
    ) -> ResourceServerRecord:
        if record.version != expected_version:
            raise ResourceServerConflict(record.id)
        saved = replace(record, version=expected_version + 1, updated_at=self._clock.now())
        try:
            await uow.resource_servers.update(saved, expected_version=expected_version)
        except ResourceServerVersionConflict:
            raise ResourceServerConflict(record.id) from None
        return saved


def _in_grace(record: ResourceServerRecord, now: datetime) -> bool:
    return record.previous_valid_until is not None and now < record.previous_valid_until
