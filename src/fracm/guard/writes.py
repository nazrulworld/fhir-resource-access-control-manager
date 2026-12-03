"""Checking write bodies under ``patient/`` scopes (FR-013a; research R8).

The guard reads the body of create, update and patch requests and refuses any write that
references a patient other than the one in context. What it cannot judge from the body (XML,
FHIRPath Patch, JSON Patch ``move``/``copy``/``remove``) becomes a required constraint.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Final, cast

from fracm.errors import FracmError
from fracm.scopes import Interaction

if TYPE_CHECKING:
    from fracm.guard.request import FhirRequest

__all__ = ["InvalidWrite", "WriteRefused", "check_write"]

_JSON: Final = frozenset({"application/fhir+json", "application/json"})
_JSON_PATCH: Final = "application/json-patch+json"
_CHECKED_PATCH_OPS: Final = frozenset({"add", "replace", "test"})
_PATIENT: Final = "Patient"


class WriteRefused(FracmError):
    """The write would reference another patient (403)."""


class InvalidWrite(FracmError):
    """The body is not a valid resource or patch for this request (400)."""


def _references(value: object) -> list[str]:
    if isinstance(value, dict):
        node = cast("dict[str, object]", value)
        ref = node.get("reference")
        own = [ref] if isinstance(ref, str) else []
        return own + [r for v in node.values() for r in _references(v)]
    if isinstance(value, list):
        return [r for v in cast("list[object]", value) for r in _references(v)]
    return []


def _patient_id(reference: str, *, base_url: str) -> str | None:
    """Return the Patient id a reference points to, or None when it is not a Patient.

    Raises:
        WriteRefused: For a Patient on another server.
    """
    head, sep, rid = reference.rpartition(f"{_PATIENT}/")
    if not sep or "/" in rid or not rid:
        return None
    if head and head != f"{base_url}/":
        msg = "the body references a patient on another server"
        raise WriteRefused(msg)
    return rid


def _check_references(references: list[str], patient: str, *, base_url: str) -> bool:
    """Refuse any other patient; return whether the context patient is referenced."""
    named = {_patient_id(r, base_url=base_url) for r in references} - {None}
    if named - {patient}:
        msg = "the body references another patient"
        raise WriteRefused(msg)
    return patient in named


def _json(body: bytes) -> object:
    try:
        return json.loads(body)
    except ValueError:
        msg = "the body is not JSON"
        raise InvalidWrite(msg) from None


def _check_patch(body: bytes, content_type: str, patient: str, *, base_url: str) -> None:
    if content_type != _JSON_PATCH:
        return  # FHIRPath Patch or XML: the resulting resource is a required constraint
    operations = _json(body)
    if not isinstance(operations, list):
        msg = "a JSON Patch body must be a list of operations"
        raise InvalidWrite(msg)
    for raw in cast("list[object]", operations):
        op = cast("dict[str, object]", raw) if isinstance(raw, dict) else {}
        if op.get("op") not in _CHECKED_PATCH_OPS:
            continue  # move/copy/remove: the resulting resource is a required constraint
        value = op.get("value")
        path = str(op.get("path", ""))
        refs = [value] if isinstance(value, str) and path.endswith("/reference") else []
        _check_references(refs + _references(value), patient, base_url=base_url)


def check_write(request: FhirRequest, body: bytes, content_type: str, patient: str) -> bool:
    """Check a create, update or patch under ``patient/`` scopes.

    Returns:
        True when the body cannot be judged here, so ``PatientMembership`` of the resulting
        resource must be required from the FHIR server.

    Raises:
        WriteRefused: When the write references another patient, contains a Patient, does not
            reference the context patient, or creates a Patient.
        InvalidWrite: When a JSON body is not a resource of the request's type.
    """
    media = content_type.split(";", maxsplit=1)[0].strip().lower()
    base_url = request.base_url
    if request.interaction is Interaction.PATCH:
        _check_patch(body, media, patient, base_url=base_url)
        return True
    if media not in _JSON:
        return True
    parsed = _json(body)
    if not isinstance(parsed, dict):
        msg = "the body is not a resource"
        raise InvalidWrite(msg)
    resource = cast("dict[str, object]", parsed)
    if resource.get("resourceType") != request.resource_type:
        msg = "the body's resourceType does not match the request"
        raise InvalidWrite(msg)
    contained = resource.get("contained")
    if isinstance(contained, list) and any(
        isinstance(c, dict) and cast("dict[str, object]", c).get("resourceType") == _PATIENT
        for c in cast("list[object]", contained)
    ):
        msg = "the body contains a Patient"
        raise WriteRefused(msg)
    references = _check_references(_references(resource), patient, base_url=base_url)
    if request.resource_type == _PATIENT:
        if request.interaction is Interaction.CREATE or resource.get("id") != patient:
            msg = "a patient token may only update its own Patient resource"
            raise WriteRefused(msg)
        return False
    if not references:
        msg = "the resource does not reference the patient in context"
        raise WriteRefused(msg)
    return False
