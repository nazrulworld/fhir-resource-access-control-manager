"""Resource servers: the parties allowed to introspect tokens (data-model.md §2)."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from datetime import datetime

    from fracm.storage.records import ResourceServerRecord

__all__ = ["IssuedCredential", "ResourceServer", "ResourceServerDraft", "ResourceServerStatus"]


class ResourceServerStatus(StrEnum):
    """Whether a resource server may introspect."""

    ACTIVE = "active"
    DISABLED = "disabled"


@dataclass(frozen=True, slots=True)
class ResourceServerDraft:
    """Input for registering a resource server.

    Attributes:
        name: A display name, 1-200 characters.
        fhir_base_urls: The configured FHIR base URLs it serves. It learns about tokens for
            these audiences only (FR-008a).
    """

    name: str
    fhir_base_urls: frozenset[str]


@dataclass(frozen=True, slots=True)
class ResourceServer:
    """A registered resource server. It never contains a credential or its digest.

    Attributes:
        id: ``rs_`` followed by 22 URL-safe characters.
        name: The display name.
        fhir_base_urls: The FHIR base URLs it serves (normalised).
        status: Active or disabled.
        created_at: Registration time (UTC).
        updated_at: Time of the last change (UTC).
        version: Optimistic-concurrency version, incremented on every change.
        previous_valid_until: Until when the credential replaced by the last rotation is still
            accepted, if any.
    """

    id: str
    name: str
    fhir_base_urls: frozenset[str]
    status: ResourceServerStatus
    created_at: datetime
    updated_at: datetime
    version: int
    previous_valid_until: datetime | None = None

    @classmethod
    def from_record(cls, record: ResourceServerRecord) -> ResourceServer:
        """Build the public view of a stored record."""
        return cls(
            id=record.id,
            name=record.name,
            fhir_base_urls=record.fhir_base_urls,
            status=ResourceServerStatus(record.status),
            created_at=record.created_at,
            updated_at=record.updated_at,
            version=record.version,
            previous_valid_until=record.previous_valid_until,
        )


@dataclass(frozen=True, slots=True)
class IssuedCredential:
    """A resource server and its new credential. The credential is shown only this once."""

    resource_server: ResourceServer
    credential: str = field(repr=False)
