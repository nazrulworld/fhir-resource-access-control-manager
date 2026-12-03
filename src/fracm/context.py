"""Launch context returned with tokens (scopes-and-launch-context.html, FR-008…FR-012)."""

from __future__ import annotations

import re
from typing import Final, Self, cast

from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_validator, model_validator

from fracm.config import is_absolute_uri

__all__ = ["FhirContextItem", "LaunchContext"]

_REFERENCE: Final = re.compile(r"[A-Z][A-Za-z]+/[A-Za-z0-9\-.]{1,64}")
_FROZEN = ConfigDict(frozen=True, extra="forbid", populate_by_name=True)


class FhirContextItem(BaseModel):
    """One ``fhirContext`` entry. At least one of reference, canonical or identifier is set."""

    model_config = _FROZEN

    reference: str | None = None
    """A relative reference such as ``Appointment/123``."""
    canonical: str | None = None
    """A canonical URL, optionally ``|version``."""
    identifier: dict[str, JsonValue] | None = None
    """A FHIR Identifier."""
    type: str | None = None
    """The resource type; recommended with ``canonical`` or ``identifier``."""
    role: str | None = None
    """An absolute URI. Absent means ``launch``."""

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.reference is None and self.canonical is None and self.identifier is None:
            msg = "fhirContext items need reference, canonical or identifier"
            raise ValueError(msg)
        if self.reference is not None and not _REFERENCE.fullmatch(self.reference):
            msg = f"fhirContext reference must look like Type/id: {self.reference!r}"
            raise ValueError(msg)
        if self.role is not None and not is_absolute_uri(self.role):
            msg = "fhirContext role must be a non-empty absolute URI"
            raise ValueError(msg)
        return self

    def to_json(self) -> dict[str, JsonValue]:
        """Return the item as it appears in the token response."""
        return cast("dict[str, JsonValue]", self.model_dump(exclude_none=True))


class LaunchContext(BaseModel):
    """Context established at launch and returned in the token response."""

    model_config = _FROZEN

    patient: str | None = Field(default=None, max_length=64)
    encounter: str | None = Field(default=None, max_length=64)
    fhir_context: tuple[FhirContextItem, ...] = Field(default=(), alias="fhirContext")
    need_patient_banner: bool | None = None
    smart_style_url: str | None = None
    intent: str | None = Field(default=None, max_length=256)
    tenant: str | None = Field(default=None, max_length=256)
    extensions: dict[str, JsonValue] = Field(default_factory=dict)
    """Extension properties; keys are absolute URIs or start with ``__``."""

    @field_validator("smart_style_url")
    @classmethod
    def _https(cls, value: str | None) -> str | None:
        if value is not None and not value.startswith("https://"):
            msg = "smart_style_url must be an https URL"
            raise ValueError(msg)
        return value

    @field_validator("extensions")
    @classmethod
    def _extension_keys(cls, value: dict[str, JsonValue]) -> dict[str, JsonValue]:
        bad = sorted(k for k in value if not (k.startswith("__") or is_absolute_uri(k)))
        if bad:
            msg = f"extension keys must be absolute URIs or start with '__': {bad}"
            raise ValueError(msg)
        return value

    def with_patient(self, patient: str) -> LaunchContext:
        """Return a copy with ``patient`` set."""
        return self.model_copy(update={"patient": patient})

    def to_token_response(self) -> dict[str, JsonValue]:
        """Return the context parameters for the token response (None values omitted)."""
        out: dict[str, JsonValue] = {}
        if self.patient is not None:
            out["patient"] = self.patient
        if self.encounter is not None:
            out["encounter"] = self.encounter
        if self.fhir_context:
            out["fhirContext"] = [item.to_json() for item in self.fhir_context]
        if self.need_patient_banner is not None:
            out["need_patient_banner"] = self.need_patient_banner
        for key in ("smart_style_url", "intent", "tenant"):
            value = getattr(self, key)
            if value is not None:
                out[key] = value
        out.update(self.extensions)
        return out

    def to_json(self) -> dict[str, JsonValue]:
        """Return a JSON-serialisable form for storage."""
        return cast("dict[str, JsonValue]", self.model_dump(mode="json", by_alias=True))
