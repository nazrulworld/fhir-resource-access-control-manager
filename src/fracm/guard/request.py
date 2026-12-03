"""Mapping an HTTP request on a FHIR base URL to a FHIR interaction (research R3).

The grammar is the FHIR RESTful API (R4 and R5, http.html): ``[type]/[id]``, ``_history``,
``_search``, compartment searches ``Patient/[id]/[type]``, ``$operation`` at system, type and
instance level, conditional interactions, and batch/transaction Bundles posted to the base.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, Protocol, cast
from urllib.parse import parse_qsl, unquote

from fracm.errors import FracmError
from fracm.fhir import is_resource_type
from fracm.scopes import Interaction

if TYPE_CHECKING:
    from collections.abc import Mapping

    from fracm.config import GuardEndpoint
    from fracm.fhir import FhirVersion

__all__ = ["FhirRequest", "MalformedRequest", "RequestParser", "parse_fhir_request"]

_PUBLIC_GET: Final = (("metadata",), (".well-known", "smart-configuration"))
_BATCH_KINDS: Final = {"batch": Interaction.BATCH, "transaction": Interaction.TRANSACTION}
_COMPARTMENT: Final = "Patient"
_ID: Final = re.compile(r"[A-Za-z0-9\-.]{1,64}")
"""FHIR ``id`` datatype (datatypes.html#id)."""


class MalformedRequest(FracmError):
    """The request is not a valid FHIR RESTful request (answered with 400)."""


@dataclass(frozen=True, slots=True)
class FhirRequest:
    """A request to a FHIR base URL, described as FHIR sees it (data-model.md §2).

    Attributes:
        base_url: The endpoint's base URL.
        fhir_version: The endpoint's FHIR version.
        method: The HTTP method (``HEAD`` is reported as ``GET``).
        interaction: The FHIR interaction; None for public requests.
        resource_type: The resource type; None for system-level interactions.
        resource_id: The logical id, for instance-level interactions.
        version_id: The version, for ``vread``.
        compartment: ``("Patient", id)`` for ``Patient/[id]/[type]`` searches.
        operation: The ``$name`` of an operation.
        conditional: Whether this is a conditional create, update, patch or delete.
        params: Search (or conditional) parameters in request order, query string then form.
        public: Whether the request needs no token (capability statement, SMART discovery,
            CORS pre-flight).
    """

    base_url: str
    fhir_version: FhirVersion
    method: str
    interaction: Interaction | None
    resource_type: str | None = None
    resource_id: str | None = None
    version_id: str | None = None
    compartment: tuple[str, str] | None = None
    operation: str | None = None
    conditional: bool = False
    params: tuple[tuple[str, str], ...] = ()
    public: bool = False


class RequestParser(Protocol):
    """Maps an HTTP request to a :class:`FhirRequest`; replaceable by integrators (FR-020)."""

    def __call__(
        self,
        method: str,
        path: str,
        query: str,
        *,
        endpoint: GuardEndpoint,
        form: Mapping[str, str] | None = None,
        body: bytes | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> FhirRequest:
        """Return the request, or raise :class:`MalformedRequest`."""
        ...


def _segments(path: str, base_path: str) -> tuple[str, ...]:
    if path != base_path and not path.startswith(f"{base_path}/"):
        msg = "the path is not under this FHIR base URL"
        raise MalformedRequest(msg)
    rest = path[len(base_path) :].removeprefix("/").removesuffix("/")
    if not rest:
        return ()
    segments = tuple(unquote(s) for s in rest.split("/"))
    if any(s in {"", ".", ".."} or "/" in s for s in segments):
        msg = "the path has empty, relative or encoded-slash segments"
        raise MalformedRequest(msg)
    return segments


def _batch_kind(body: bytes | None) -> Interaction:
    try:
        parsed: object = json.loads(body or b"")
    except ValueError:
        parsed = None
    bundle = cast("dict[str, object]", parsed) if isinstance(parsed, dict) else {}
    kind = bundle.get("type")
    if (
        bundle.get("resourceType") != "Bundle"
        or not isinstance(kind, str)
        or kind not in _BATCH_KINDS
    ):
        msg = "a POST to the base URL must carry a batch or transaction Bundle"
        raise MalformedRequest(msg)
    return _BATCH_KINDS[kind]


def _operation(segment: str) -> str | None:
    if not segment.startswith("$"):
        return None
    if len(segment) == 1:
        msg = "an operation needs a name"
        raise MalformedRequest(msg)
    return segment


@dataclass(frozen=True, slots=True)
class _Parsed:
    interaction: Interaction
    resource_type: str | None = None
    resource_id: str | None = None
    version_id: str | None = None
    compartment: tuple[str, str] | None = None
    operation: str | None = None
    conditional: bool = False


def _bad(method: str, segments: tuple[str, ...]) -> MalformedRequest:
    return MalformedRequest(f"{method} /{'/'.join(segments)} is not a FHIR RESTful interaction")


def _system(method: str, segments: tuple[str, ...], body: bytes | None) -> _Parsed:
    match segments, method:
        case (), "GET":
            return _Parsed(Interaction.SEARCH_SYSTEM)
        case (), "POST":
            return _Parsed(_batch_kind(body))
        case ("_search",), "POST":
            return _Parsed(Interaction.SEARCH_SYSTEM)
        case ("_history",), "GET":
            return _Parsed(Interaction.HISTORY_SYSTEM)
        case (name,), "GET" | "POST" if (op := _operation(name)) is not None:
            return _Parsed(Interaction.OPERATION, operation=op)
        case _:
            pass
    raise _bad(method, segments)


def _typed(  # noqa: PLR0912 - one case per row of the R3 grammar table
    method: str, segments: tuple[str, ...], *, conditional: bool, has_params: bool
) -> _Parsed:
    rtype = segments[0]
    match segments[1:], method:
        case (), "GET":
            return _Parsed(Interaction.SEARCH_TYPE, rtype)
        case (), "POST":
            return _Parsed(Interaction.CREATE, rtype, conditional=conditional)
        case (), "PUT" | "PATCH" | "DELETE" if has_params:
            kinds = {"PUT": Interaction.UPDATE, "PATCH": Interaction.PATCH}
            return _Parsed(kinds.get(method, Interaction.DELETE), rtype, conditional=True)
        case ("_search",), "POST":
            return _Parsed(Interaction.SEARCH_TYPE, rtype)
        case ("_history",), "GET":
            return _Parsed(Interaction.HISTORY_TYPE, rtype)
        case (name,), "GET" | "POST" if (op := _operation(name)) is not None:
            return _Parsed(Interaction.OPERATION, rtype, operation=op)
        case (rid,), "GET":
            return _Parsed(Interaction.READ, rtype, rid)
        case (rid,), "PUT":
            return _Parsed(Interaction.UPDATE, rtype, rid)
        case (rid,), "PATCH":
            return _Parsed(Interaction.PATCH, rtype, rid)
        case (rid,), "DELETE":
            return _Parsed(Interaction.DELETE, rtype, rid)
        case (rid, "_history"), "GET":
            return _Parsed(Interaction.HISTORY_INSTANCE, rtype, rid)
        case (rid, "_history", vid), "GET":
            return _Parsed(Interaction.VREAD, rtype, rid, vid)
        case (rid, name), "GET" | "POST" if (op := _operation(name)) is not None:
            return _Parsed(Interaction.OPERATION, rtype, rid, operation=op)
        case (rid, target), "GET" if rtype == _COMPARTMENT:
            return _Parsed(Interaction.SEARCH_TYPE, target, compartment=(_COMPARTMENT, rid))
        case _:
            pass
    raise _bad(method, segments)


def parse_fhir_request(
    method: str,
    path: str,
    query: str,
    *,
    endpoint: GuardEndpoint,
    form: Mapping[str, str] | None = None,
    body: bytes | None = None,
    headers: Mapping[str, str] | None = None,
) -> FhirRequest:
    """Describe an HTTP request to ``endpoint`` as a FHIR interaction.

    Args:
        method: The HTTP method.
        path: The request path (percent-encoded, as received).
        query: The raw query string.
        endpoint: The guarded FHIR base URL the path belongs to.
        form: The form fields of a ``_search`` POST, merged after the query parameters.
        body: The request body, needed only to tell batch from transaction Bundles.
        headers: Lower-case request headers; ``if-none-exist`` marks a conditional create.

    Raises:
        MalformedRequest: For anything that is not a FHIR RESTful request, or names a resource
            type unknown to the endpoint's FHIR version.
    """
    method = "GET" if method.upper() == "HEAD" else method.upper()
    segments = _segments(path, endpoint.path)
    if method == "OPTIONS" or (method == "GET" and segments in _PUBLIC_GET):
        return FhirRequest(
            base_url=endpoint.base_url,
            fhir_version=endpoint.fhir_version,
            method=method,
            interaction=None,
            public=True,
        )
    if method not in {"GET", "POST", "PUT", "PATCH", "DELETE"}:
        raise _bad(method, segments)
    params = tuple(parse_qsl(query, keep_blank_values=True)) + tuple((form or {}).items())
    parsed = _route(method, segments, body=body, headers=headers or {}, has_params=bool(params))
    _check(parsed, endpoint.fhir_version)
    return FhirRequest(
        base_url=endpoint.base_url,
        fhir_version=endpoint.fhir_version,
        method=method,
        interaction=parsed.interaction,
        resource_type=parsed.resource_type,
        resource_id=parsed.resource_id,
        version_id=parsed.version_id,
        compartment=parsed.compartment,
        operation=parsed.operation,
        conditional=parsed.conditional,
        params=params,
    )


def _route(
    method: str,
    segments: tuple[str, ...],
    *,
    body: bytes | None,
    headers: Mapping[str, str],
    has_params: bool,
) -> _Parsed:
    if not segments or segments[0].startswith(("_", "$")):
        return _system(method, segments, body)
    if segments in _PUBLIC_GET:
        raise _bad(method, segments)
    conditional = method == "POST" and "if-none-exist" in headers
    return _typed(method, segments, conditional=conditional, has_params=has_params)


def _check(parsed: _Parsed, version: FhirVersion) -> None:
    compartment: tuple[str | None, str | None] = parsed.compartment or (None, None)
    ids = (parsed.resource_id, parsed.version_id, compartment[1])
    if any(i is not None and not _ID.fullmatch(i) for i in ids):
        msg = "a logical id or version id is not a valid FHIR id"
        raise MalformedRequest(msg)
    for rtype in (parsed.resource_type, compartment[0]):
        if rtype is not None and not is_resource_type(rtype, version):
            msg = f"{rtype!r} is not a {version} resource type"
            raise MalformedRequest(msg)
