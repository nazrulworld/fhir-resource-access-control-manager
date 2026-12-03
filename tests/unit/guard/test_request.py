"""Mapping HTTP requests to FHIR interactions (research R3; FHIR RESTful API)."""

from __future__ import annotations

import json

import pytest

from fracm.config import GuardEndpoint
from fracm.fhir import FhirVersion
from fracm.guard.request import FhirRequest, MalformedRequest, parse_fhir_request
from fracm.scopes import Interaction

R4 = GuardEndpoint(base_url="https://ehr.example.org/r4")
R5 = GuardEndpoint(base_url="https://ehr.example.org/r5", fhir_version=FhirVersion.R5)
ROOT = GuardEndpoint(base_url="https://ehr.example.org")


def parse(
    method: str,
    path: str,
    query: str = "",
    *,
    endpoint: GuardEndpoint = R4,
    **kwargs: object,
) -> FhirRequest:
    return parse_fhir_request(method, path, query, endpoint=endpoint, **kwargs)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("method", "path", "query", "interaction", "rtype", "rid", "vid"),
    [
        ("GET", "/r4/Observation/1", "", Interaction.READ, "Observation", "1", None),
        ("HEAD", "/r4/Observation/1", "", Interaction.READ, "Observation", "1", None),
        ("GET", "/r4/Observation/1/_history/2", "", Interaction.VREAD, "Observation", "1", "2"),
        (
            "GET",
            "/r4/Observation/1/_history",
            "",
            Interaction.HISTORY_INSTANCE,
            "Observation",
            "1",
            None,
        ),
        (
            "GET",
            "/r4/Observation/_history",
            "",
            Interaction.HISTORY_TYPE,
            "Observation",
            None,
            None,
        ),
        ("GET", "/r4/_history", "", Interaction.HISTORY_SYSTEM, None, None, None),
        ("GET", "/r4/Observation", "code=1", Interaction.SEARCH_TYPE, "Observation", None, None),
        ("GET", "/r4/Observation/", "", Interaction.SEARCH_TYPE, "Observation", None, None),
        ("GET", "/r4", "_type=Observation", Interaction.SEARCH_SYSTEM, None, None, None),
        ("GET", "/r4/", "", Interaction.SEARCH_SYSTEM, None, None, None),
        ("POST", "/r4/Observation", "", Interaction.CREATE, "Observation", None, None),
        ("PUT", "/r4/Observation/1", "", Interaction.UPDATE, "Observation", "1", None),
        ("PATCH", "/r4/Observation/1", "", Interaction.PATCH, "Observation", "1", None),
        ("DELETE", "/r4/Observation/1", "", Interaction.DELETE, "Observation", "1", None),
    ],
)
def test_interactions(
    method: str,
    path: str,
    query: str,
    interaction: Interaction,
    rtype: str | None,
    rid: str | None,
    vid: str | None,
) -> None:
    request = parse(method, path, query)
    assert request.interaction is interaction
    assert (request.resource_type, request.resource_id, request.version_id) == (rtype, rid, vid)
    assert not request.public
    assert not request.conditional
    assert request.base_url == R4.base_url
    assert request.method == ("GET" if method == "HEAD" else method)


def test_search_parameters_and_post_search() -> None:
    get = parse("GET", "/r4/Observation", "code=a&code=b&_include=Observation:subject")
    assert get.params == (("code", "a"), ("code", "b"), ("_include", "Observation:subject"))
    post = parse("POST", "/r4/Observation/_search", "status=final", form={"code": "a"})
    assert post.interaction is Interaction.SEARCH_TYPE
    assert post.params == (("status", "final"), ("code", "a"))
    system = parse("POST", "/r4/_search", form={"_type": "Patient"})
    assert system.interaction is Interaction.SEARCH_SYSTEM
    assert system.params == (("_type", "Patient"),)


def test_patient_compartment_search() -> None:
    request = parse("GET", "/r4/Patient/p1/Observation", "code=x")
    assert request.interaction is Interaction.SEARCH_TYPE
    assert request.resource_type == "Observation"
    assert request.compartment == ("Patient", "p1")
    assert request.params == (("code", "x"),)


def test_conditional_interactions() -> None:
    create = parse("POST", "/r4/Observation", headers={"if-none-exist": "identifier=x"})
    assert create.interaction is Interaction.CREATE
    assert create.conditional
    for method, interaction in (
        ("PUT", Interaction.UPDATE),
        ("PATCH", Interaction.PATCH),
        ("DELETE", Interaction.DELETE),
    ):
        request = parse(method, "/r4/Observation", "identifier=x")
        assert request.interaction is interaction
        assert request.conditional
        assert request.resource_id is None


def test_operations_at_every_level() -> None:
    system = parse("POST", "/r4/$export")
    typed = parse("GET", "/r4/Patient/$everything")
    instance = parse("GET", "/r4/Patient/p1/$everything")
    for request, rtype, rid in (
        (system, None, None),
        (typed, "Patient", None),
        (instance, "Patient", "p1"),
    ):
        assert request.interaction is Interaction.OPERATION
        assert (request.resource_type, request.resource_id) == (rtype, rid)
    assert instance.operation == "$everything"


@pytest.mark.parametrize(
    ("kind", "interaction"),
    [("batch", Interaction.BATCH), ("transaction", Interaction.TRANSACTION)],
)
def test_batch_and_transaction(kind: str, interaction: Interaction) -> None:
    body = json.dumps({"resourceType": "Bundle", "type": kind, "entry": []}).encode()
    assert parse("POST", "/r4", body=body).interaction is interaction
    assert parse("POST", "/r4/", body=body).interaction is interaction


@pytest.mark.parametrize(
    "body",
    [
        b"",
        b"not json",
        b"[]",
        json.dumps({"resourceType": "Patient"}).encode(),
        json.dumps({"resourceType": "Bundle", "type": "searchset"}).encode(),
    ],
)
def test_post_to_base_needs_a_batch_or_transaction(body: bytes) -> None:
    with pytest.raises(MalformedRequest):
        parse("POST", "/r4", body=body)


def test_public_paths() -> None:
    for method, path in (
        ("GET", "/r4/metadata"),
        ("GET", "/r4/.well-known/smart-configuration"),
        ("OPTIONS", "/r4/Observation"),
    ):
        request = parse(method, path)
        assert request.public
        assert request.interaction is None


def test_root_endpoint_and_versions() -> None:
    assert parse("GET", "/Observation/1", endpoint=ROOT).resource_type == "Observation"
    assert parse("GET", "/r5/ActorDefinition/1", endpoint=R5).fhir_version is FhirVersion.R5
    with pytest.raises(MalformedRequest):
        parse("GET", "/r4/ActorDefinition/1")


@pytest.mark.parametrize(
    ("method", "path", "query"),
    [
        ("GET", "/other/Observation", ""),
        ("GET", "/r4x/Observation", ""),
        ("GET", "/r4/NotAType", ""),
        ("GET", "/r4/Observation/1/extra", ""),
        ("GET", "/r4/Observation/1/_history/2/extra", ""),
        ("GET", "/r4/Patient/p1/NotAType", ""),
        ("GET", "/r4/Observation/../Patient/1", ""),
        ("GET", "/r4/Observation/./1", ""),
        ("GET", "/r4/Observation//1", ""),
        ("GET", "/r4/Observation/a%2Fb", ""),
        ("PUT", "/r4/Observation", ""),
        ("PATCH", "/r4/Observation", ""),
        ("DELETE", "/r4/Observation", ""),
        ("POST", "/r4/Observation/1", ""),
        ("PUT", "/r4/Observation/_history", ""),
        ("POST", "/r4/_history", ""),
        ("TRACE", "/r4/Observation", ""),
        ("GET", "/r4/_search", ""),
        ("POST", "/r4/metadata", ""),
        ("GET", "/r4/Observation/$", ""),
    ],
)
def test_malformed_requests(method: str, path: str, query: str) -> None:
    with pytest.raises(MalformedRequest):
        parse(method, path, query)


def test_percent_encoding_is_decoded() -> None:
    request = parse("GET", "/r4/Observation/abc%2D1")
    assert request.resource_id == "abc-1"
    search = parse("GET", "/r4/Observation", "code=http%3A%2F%2Floinc.org%7C1234-5")
    assert search.params == (("code", "http://loinc.org|1234-5"),)


@pytest.mark.parametrize("bad", ["_x", "a b", "a" * 65, "a%40b"])
def test_ids_follow_the_fhir_id_type(bad: str) -> None:
    with pytest.raises(MalformedRequest):
        parse("GET", f"/r4/Observation/{bad}")
    with pytest.raises(MalformedRequest):
        parse("GET", f"/r4/Patient/{bad}/Observation")
    with pytest.raises(MalformedRequest):
        parse("GET", f"/r4/Observation/1/_history/{bad}")
