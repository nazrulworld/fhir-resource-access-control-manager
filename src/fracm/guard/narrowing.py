"""Restricting searches to what the token allows (research R6, R7).

Patient narrowing keeps ``patient/`` searches inside the Patient compartment of the context
patient. Parameters that could reach other patients (chains, ``_has``, modifiers on patient
links) are refused, because the guard cannot prove where they lead.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from fracm.errors import FracmError
from fracm.fhir import patient_compartment

if TYPE_CHECKING:
    from fracm.guard.request import FhirRequest
    from fracm.scopes import Constraint

__all__ = [
    "CannotProve",
    "OutsideGrant",
    "linking_parameters",
    "narrow_granular",
    "narrow_patient_search",
    "refers_to_patient",
]

_ALWAYS_LINKING: Final = frozenset({"patient"})
"""``patient`` is a patient-linking search parameter on most compartment types."""
_SELF: Final = "{def}"


class CannotProve(FracmError):
    """The request might reach data outside the grant, so it is refused (fail closed)."""


class OutsideGrant(FracmError):
    """A search asks only for values outside a granular grant (403 ``insufficient_scope``)."""


def linking_parameters(request: FhirRequest) -> tuple[str, ...]:
    """Return the search parameters linking ``request.resource_type`` to a Patient."""
    params = patient_compartment(request.fhir_version).get(str(request.resource_type), ())
    return tuple(p for p in params if p != _SELF)


def refers_to_patient(value: str, patient: str, *, base_url: str) -> bool:
    """Return whether a reference search value names exactly the context patient."""
    return value in {patient, f"Patient/{patient}", f"{base_url}/Patient/{patient}"}


def _check_unprovable(name: str) -> None:
    base = name.partition(":")[0]
    if "." in base or base == "_has":
        msg = f"{name!r} may reach other patients"
        raise CannotProve(msg)


def narrow_patient_search(request: FhirRequest, patient: str) -> tuple[tuple[str, str], ...] | None:
    """Return the search parameters restricted to ``patient``, or None when already restricted.

    Raises:
        CannotProve: When the search names another patient or uses parameters whose reach
            cannot be proven (chains, ``_has``, modifiers on patient links).
    """
    for name, _ in request.params:
        _check_unprovable(name)
    if request.compartment is not None:
        if request.compartment[1] != patient:
            msg = "the compartment search names another patient"
            raise CannotProve(msg)
        return None
    if request.resource_type == "Patient":
        return _narrow_patient_type(request, patient)
    links = set(linking_parameters(request)) | _ALWAYS_LINKING
    found = False
    for name, value in request.params:
        base, _, modifier = name.partition(":")
        if base not in links:
            continue
        if modifier not in {"", "Patient"}:
            msg = f"the modifier of {name!r} cannot be proven to stay with the patient"
            raise CannotProve(msg)
        if not all(
            refers_to_patient(v, patient, base_url=request.base_url) for v in value.split(",")
        ):
            msg = f"{name!r} names another patient"
            raise CannotProve(msg)
        found = True
    if found:
        return None
    compartment_params = linking_parameters(request)
    if "patient" in compartment_params:
        added = ("patient", patient)
    else:
        added = (compartment_params[0], f"Patient/{patient}")
    return (*request.params, added)


def _narrow_patient_type(request: FhirRequest, patient: str) -> tuple[tuple[str, str], ...] | None:
    ids = [v for n, v in request.params if n == "_id"]
    if any(i != patient for value in ids for i in value.split(",")):
        msg = "the search names another patient"
        raise CannotProve(msg)
    return None if ids else (*request.params, ("_id", patient))


def _allowed_values(
    alternatives: tuple[frozenset[Constraint], ...],
) -> dict[str, tuple[str, ...]]:
    """Return parameter -> granted values when one FHIR search can express the grant.

    Expressible forms (research R7): every alternative constrains the same single parameter
    (values are ORed), or a single alternative constrains distinct parameters (ANDed).

    Raises:
        CannotProve: For any other combination.
    """
    if len(alternatives) == 1:
        [only] = alternatives
        names = [c.name for c in only]
        if len(names) == len(set(names)):
            return {c.name: (c.value,) for c in sorted(only)}
    elif all(len(a) == 1 for a in alternatives):
        distinct = {c.name for a in alternatives for c in a}
        if len(distinct) == 1:
            values = sorted({c.value for a in alternatives for c in a})
            return {distinct.pop(): tuple(values)}
    msg = "the granular grant cannot be expressed as one search"
    raise CannotProve(msg)


def _narrow_value(value: str, granted: tuple[str, ...]) -> str | None:
    """Return ``value`` reduced to a granted token value, or None when it is outside the grant.

    A granted ``code`` matches ``code`` and ``system|code``; a granted ``system|code`` matches
    only that pair, and a bare ``code`` is narrowed to it.
    """
    for grant in granted:
        system, sep, code = grant.rpartition("|")
        if value == grant:
            return value
        if sep and "|" not in value and value == code:
            return grant
        if not sep and "|" in value and value.rpartition("|")[2] == grant and value[0] != "|":
            return value
        del system
    return None


def narrow_granular(
    params: tuple[tuple[str, str], ...], alternatives: tuple[frozenset[Constraint], ...]
) -> tuple[tuple[str, str], ...]:
    """Restrict search parameters to a granular grant (FR-015).

    Values outside the grant are dropped; a granted parameter the client did not send is added.

    Raises:
        CannotProve: When the grant cannot be expressed as one search, or a constrained
            parameter carries a modifier.
        OutsideGrant: When a constrained parameter keeps no granted value (clarification 5).
    """
    allowed = _allowed_values(alternatives)
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for name, value in params:
        base, _, modifier = name.partition(":")
        if base not in allowed:
            out.append((name, value))
            continue
        if modifier:
            msg = f"{name!r} cannot be narrowed"
            raise CannotProve(msg)
        kept = [k for v in value.split(",") if (k := _narrow_value(v, allowed[base])) is not None]
        if not kept:
            msg = f"{name!r} asks only for values outside the grant"
            raise OutsideGrant(msg)
        out.append((name, ",".join(dict.fromkeys(kept))))
        seen.add(base)
    out += [
        (name, ",".join(values)) for name, values in sorted(allowed.items()) if name not in seen
    ]
    return tuple(out)
