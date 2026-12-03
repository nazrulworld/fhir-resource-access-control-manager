"""An in-memory reference FHIR server that enforces the guard's required constraints.

It exists for the conformance kit (FR-022): integrators compare their own server's behaviour
with it, and fracm's tests run every guard scenario through it. It is a test fixture, not a
production FHIR server: it supports read, vread, instance history, search (``_id``, token and
reference parameters, ``_include``), create, update, JSON Patch and delete, all in memory.

It declares :class:`~fracm.guard.EnforcementCapabilities` with both kinds enabled and applies
them as FR-013 requires: a by-id target that violates a constraint is answered exactly like a
missing resource (404), and a write whose result would violate one is refused (403).
"""

from __future__ import annotations

import copy
import json
from typing import TYPE_CHECKING, Final, cast
from urllib.parse import parse_qsl

from fracm.fhir import patient_compartment
from fracm.guard.context import (
    SCOPE_KEY,
    AccessContext,
    EnforcementCapabilities,
    PatientMembership,
)
from fracm.guard.errors import FHIR_JSON, IssueCode, operation_outcome
from fracm.guard.request import FhirRequest, MalformedRequest, parse_fhir_request
from fracm.guard.types import request_path
from fracm.scopes import Interaction

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from pydantic import JsonValue

    from fracm.config import GuardEndpoint
    from fracm.guard.context import RequiredConstraint
    from fracm.guard.types import Receive, Scope, Send
    from fracm.scopes import Constraint

__all__ = ["ReferenceFhirServer"]

Resource = dict[str, "JsonValue"]

_ALIASES: Final = {"patient": ("patient", "subject")}
"""Search parameters whose element name differs (Observation.patient searches subject)."""

_NOT_FOUND: Final = b'{"resourceType":"OperationOutcome","issue":[{"severity":"error","code":"not-found","diagnostics":"Resource not found."}]}'  # noqa: E501
_PATCH_OPS: Final = {"add", "replace", "remove"}


class _Problem(Exception):
    def __init__(self, status: int, body: bytes) -> None:
        self.status = status
        self.body = body


def _invalid() -> _Problem:
    return _Problem(400, operation_outcome(IssueCode.INVALID))


def _forbidden() -> _Problem:
    return _Problem(403, operation_outcome(IssueCode.FORBIDDEN))


def _missing() -> _Problem:
    return _Problem(404, _NOT_FOUND)


def _references(value: object) -> list[str]:
    """Return every ``reference`` string inside ``value``."""
    if isinstance(value, dict):
        node = cast("dict[str, object]", value)
        ref = node.get("reference")
        own = [ref] if isinstance(ref, str) else []
        return own + [r for v in node.values() for r in _references(v)]
    if isinstance(value, list):
        return [r for v in cast("list[object]", value) for r in _references(v)]
    return []


def _codes(value: object) -> list[tuple[str | None, str]]:
    """Return ``(system, code)`` pairs of a code, Coding, CodeableConcept or list of them."""
    if isinstance(value, str):
        return [(None, value)]
    if isinstance(value, list):
        return [c for v in cast("list[object]", value) for c in _codes(v)]
    if isinstance(value, dict):
        node = cast("dict[str, object]", value)
        code, system = node.get("code"), node.get("system")
        if isinstance(code, str):
            return [(system if isinstance(system, str) else None, code)]
        return _codes(node.get("coding", []))
    return []


def _elements(resource: Resource, param: str) -> list[object]:
    return [resource[name] for name in _ALIASES.get(param, (param,)) if name in resource]


def _token_matches(resource: Resource, param: str, wanted: str) -> bool:
    system, sep, code = wanted.rpartition("|")
    pairs = [c for e in _elements(resource, param) for c in _codes(e)]
    return any(code == c and (not sep or system == s) for s, c in pairs)


def _reference_matches(resource: Resource, param: str, wanted: str) -> bool:
    refs = [r for e in _elements(resource, param) for r in _references(e)]
    return any(r == wanted or r.endswith(f"/{wanted}") for r in refs)


def _value_matches(resource: Resource, param: str, value: str) -> bool:
    if param == "_id":
        return resource.get("id") == value
    return _reference_matches(resource, param, value) or _token_matches(resource, param, value)


class ReferenceFhirServer:
    """In-memory FHIR server enforcing patient membership and search constraints.

    Args:
        endpoint: The FHIR base URL it serves.
    """

    capabilities: Final = EnforcementCapabilities(patient_membership=True, search_constraints=True)

    def __init__(self, *, endpoint: GuardEndpoint) -> None:
        self.endpoint = endpoint
        self._compartment = patient_compartment(endpoint.fhir_version)
        self._store: dict[tuple[str, str], Resource] = {}
        self._next_id = 1

    def seed(self, resources: Iterable[Mapping[str, JsonValue]]) -> None:
        """Store resources as version 1 (each needs ``resourceType`` and ``id``)."""
        for resource in resources:
            stored: Resource = {**resource, "meta": {"versionId": "1"}}
            self._store[str(resource["resourceType"]), str(resource["id"])] = stored

    # --- constraint semantics --------------------------------------------------------------

    def _member(self, resource: Resource, patient_id: str) -> bool:
        rtype = str(resource.get("resourceType"))
        if rtype == "Patient":
            return resource.get("id") == patient_id
        params = self._compartment.get(rtype, ())
        wanted = f"Patient/{patient_id}"
        return any(
            r == wanted for p in params for e in _elements(resource, p) for r in _references(e)
        )

    @staticmethod
    def _satisfies_alternative(resource: Resource, alternative: frozenset[Constraint]) -> bool:
        return all(_value_matches(resource, c.name, c.value) for c in alternative)

    def _allowed(self, resource: Resource, required: tuple[RequiredConstraint, ...]) -> bool:
        rtype = resource.get("resourceType")
        for constraint in required:
            if constraint.resource_type != rtype:
                continue
            if isinstance(constraint, PatientMembership):
                if not self._member(resource, constraint.patient_id):
                    return False
            elif not any(self._satisfies_alternative(resource, a) for a in constraint.alternatives):
                return False
        return True

    # --- ASGI --------------------------------------------------------------------------------

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Serve one request."""
        if scope.get("type") != "http":
            return
        body = b""
        while True:
            message = await receive()
            body += cast("bytes", message.get("body", b""))
            if not message.get("more_body"):
                break
        context = scope.get(SCOPE_KEY)
        required = context.required if isinstance(context, AccessContext) else ()
        try:
            status, payload = self._handle(scope, body, required)
        except _Problem as problem:
            status, payload = problem.status, problem.body
        if isinstance(context, AccessContext):
            for constraint in context.required:
                context.acknowledge(constraint)
        headers = [(b"content-type", FHIR_JSON.encode())] if payload else []
        await send({"type": "http.response.start", "status": status, "headers": headers})
        await send({"type": "http.response.body", "body": payload})

    def _handle(
        self, scope: Scope, body: bytes, required: tuple[RequiredConstraint, ...]
    ) -> tuple[int, bytes]:
        query = cast("bytes", scope.get("query_string", b"")).decode("latin-1")
        method = str(scope.get("method", "GET"))
        headers = dict(cast("list[tuple[bytes, bytes]]", scope.get("headers", [])))
        is_form = headers.get(b"content-type", b"").startswith(b"application/x-www-form-urlencoded")
        form = dict(parse_qsl(body.decode("latin-1"))) if method == "POST" and is_form else None
        try:
            request = parse_fhir_request(
                method, request_path(scope), query, endpoint=self.endpoint, form=form, body=body
            )
        except MalformedRequest:
            raise _invalid() from None
        if request.public:
            return 200, json.dumps(
                {"resourceType": "CapabilityStatement", "fhirVersion": str(request.fhir_version)}
            ).encode()
        match request.interaction:
            case Interaction.SEARCH_TYPE:
                return 200, self._bundle("searchset", self._search(request, required))
            case Interaction.READ | Interaction.VREAD:
                resource = self._target(request, required)
                if request.version_id not in {None, self._version(resource)}:
                    raise _missing()
                return 200, json.dumps(resource).encode()
            case Interaction.HISTORY_INSTANCE:
                return 200, self._bundle("history", [self._target(request, required)])
            case Interaction.CREATE:
                return 201, self._write(request, body, required, existing=None)
            case Interaction.UPDATE:
                current = self._target(request, required)
                return 200, self._write(request, body, required, existing=current)
            case Interaction.PATCH:
                current = self._target(request, required)
                patched = json.dumps(self._apply_patch(current, body)).encode()
                return 200, self._write(request, patched, required, existing=current)
            case Interaction.DELETE:
                self._target(request, required)
                del self._store[str(request.resource_type), str(request.resource_id)]
                return 204, b""
            case _:
                raise _invalid()

    def _target(self, request: FhirRequest, required: tuple[RequiredConstraint, ...]) -> Resource:
        resource = self._store.get((str(request.resource_type), str(request.resource_id)))
        if resource is None or not self._allowed(resource, required):
            raise _missing()
        return resource

    @staticmethod
    def _version(resource: Resource) -> str:
        meta = resource.get("meta")
        return str(meta.get("versionId")) if isinstance(meta, dict) else "1"

    def _search(
        self, request: FhirRequest, required: tuple[RequiredConstraint, ...]
    ) -> list[Resource]:
        includes: list[str] = []
        filters: list[tuple[str, list[str]]] = []
        for name, value in request.params:
            if name == "_include":
                includes.append(value)
            elif ":" in name or (name.startswith("_") and name != "_id"):
                raise _invalid()
            else:
                filters.append((name, value.split(",")))
        if request.compartment is not None:
            filters.append(("patient", [request.compartment[1]]))
        results = [
            r
            for (rtype, _), r in sorted(self._store.items())
            if rtype == request.resource_type
            and all(any(_value_matches(r, n, v) for v in values) for n, values in filters)
            and self._allowed(r, required)
        ]
        included: list[Resource] = []
        for spec in includes:
            param = spec.split(":")[1] if ":" in spec else ""
            for resource in results:
                for ref in (r for e in _elements(resource, param) for r in _references(e)):
                    rtype, _, rid = ref.partition("/")
                    target = self._store.get((rtype, rid))
                    if (
                        target is not None
                        and target not in included
                        and self._allowed(target, required)
                    ):
                        included.append(target)
        return results + included

    @staticmethod
    def _bundle(kind: str, resources: list[Resource]) -> bytes:
        entries = [{"resource": r} for r in resources]
        return json.dumps({"resourceType": "Bundle", "type": kind, "entry": entries}).encode()

    @staticmethod
    def _apply_patch(resource: Resource, body: bytes) -> Resource:
        try:
            parsed: object = json.loads(body)
        except ValueError:
            raise _invalid() from None
        operations = cast("list[object]", parsed) if isinstance(parsed, list) else [None]
        result: Resource = copy.deepcopy(resource)  # a refused patch must not touch the store
        for raw in operations:
            op = cast("dict[str, JsonValue]", raw) if isinstance(raw, dict) else {}
            if op.get("op") not in _PATCH_OPS:
                raise _invalid()
            parts = str(op.get("path", "")).removeprefix("/").split("/")
            target: object = result
            for part in parts[:-1]:
                target = (
                    cast("dict[str, object]", target).get(part)
                    if isinstance(target, dict)
                    else None
                )
            if not isinstance(target, dict):
                raise _invalid()
            node = cast("dict[str, JsonValue]", target)
            if op["op"] == "remove":
                node.pop(parts[-1], None)
            else:
                node[parts[-1]] = op.get("value")
        return result

    def _write(
        self,
        request: FhirRequest,
        body: bytes,
        required: tuple[RequiredConstraint, ...],
        *,
        existing: Resource | None,
    ) -> bytes:
        try:
            parsed: object = json.loads(body)
        except ValueError:
            raise _invalid() from None
        if not isinstance(parsed, dict):
            raise _invalid()
        resource = cast("Resource", parsed)
        if resource.get("resourceType") != request.resource_type:
            raise _invalid()
        if existing is None:
            resource["id"] = f"new-{self._next_id}"
            self._next_id += 1
            version = 1
        else:
            resource["id"] = request.resource_id
            version = int(self._version(existing)) + 1
        resource["meta"] = {"versionId": str(version)}
        if not self._allowed(resource, required):
            raise _forbidden()
        self._store[str(request.resource_type), str(resource["id"])] = resource
        return json.dumps(resource).encode()
