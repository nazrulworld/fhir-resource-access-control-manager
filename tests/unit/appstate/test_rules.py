"""Shape rules of App State requests (feature 006 data-model.md §2, FR-007-FR-010; T023)."""

from __future__ import annotations

import json

import pytest

from fracm.appstate.rules import (
    CODE,
    CREATE_IDS,
    ELEMENTS,
    EXTENSION,
    NOT_BASIC,
    PRECONDITION,
    QUERY,
    SUBJECT,
    TOO_LARGE,
    RuleError,
    check_body,
    parse_if_match,
    parse_query,
)
from fracm.config import APP_STATE_SUBJECT_TYPES

BASE = "https://ehr.example.org/r4"
SYSTEM = "https://a.example.org/state"
LIMIT = 256 * 1024
SECRET = "submitted-value-9f3"


def resource(**overrides: object) -> dict[str, object]:
    data: dict[str, object] = {
        "resourceType": "Basic",
        "code": {"coding": [{"system": SYSTEM, "code": "keys"}]},
        "subject": {"reference": f"{BASE}/Patient/a"},
        "extension": [{"url": "https://a.example.org/x", "valueString": "v"}],
    }
    data.update(overrides)
    return {k: v for k, v in data.items() if v is not None}


def check(
    body: bytes | dict[str, object],
    *,
    record_id: str | None = None,
    value_types: frozenset[str] = frozenset({"valueString"}),
) -> object:
    raw = body if isinstance(body, bytes) else json.dumps(body).encode()
    return check_body(
        raw,
        record_id=record_id,
        base=BASE,
        max_bytes=LIMIT,
        subject_types=APP_STATE_SUBJECT_TYPES,
        extension_value_types=value_types,
    )


def refused(body: bytes | dict[str, object], **kwargs: object) -> RuleError:
    with pytest.raises(RuleError) as caught:
        check(body, **kwargs)  # type: ignore[arg-type]
    assert SECRET not in caught.value.text
    return caught.value


def test_a_valid_body() -> None:
    parsed = check(resource())
    assert str(parsed.code) == f"{SYSTEM}|keys"  # type: ignore[attr-defined]
    assert parsed.subject == f"{BASE}/Patient/a"  # type: ignore[attr-defined]
    global_state = check(resource(subject=None, extension=None, meta={"tag": []}))
    assert global_state.subject is None  # type: ignore[attr-defined]
    updated = check(resource(id="r1", meta={"versionId": "1"}), record_id="r1")
    assert updated.resource["id"] == "r1"  # type: ignore[attr-defined]


@pytest.mark.smart("SMART-APPSTATE-08")
def test_step_1_size() -> None:
    error = refused(b"{" + b" " * LIMIT + b"}")
    assert (error.status, error.issue, error.text) == (413, "too-long", TOO_LARGE)


@pytest.mark.parametrize(
    "body",
    [b"not json", b"\xff\xfe", b"[]", json.dumps({"resourceType": "Observation"}).encode()],
)
def test_step_2_a_basic_resource(body: bytes) -> None:
    error = refused(body)
    assert (error.status, error.text) == (400, NOT_BASIC)


@pytest.mark.parametrize("overrides", [{"text": SECRET}, {"language": "en"}, {"meta": SECRET}])
def test_step_3_allowed_elements(overrides: dict[str, object]) -> None:
    assert refused(resource(**overrides)).text == ELEMENTS


@pytest.mark.smart("SMART-APPSTATE-07")
@pytest.mark.parametrize("overrides", [{"id": "x"}, {"meta": {"versionId": "1"}}])
def test_step_4_no_ids_on_create(overrides: dict[str, object]) -> None:
    assert refused(resource(**overrides)).text == CREATE_IDS


@pytest.mark.smart("SMART-APPSTATE-10")
@pytest.mark.parametrize("given", [None, "other"])
def test_step_4_update_id_matches_the_url(given: str | None) -> None:
    error = refused(resource(id=given), record_id="r1")
    assert (error.status, error.text) == (412, PRECONDITION)


@pytest.mark.smart("SMART-APPSTATE-04")
@pytest.mark.parametrize(
    "code",
    [
        None,
        SECRET,
        {"coding": []},
        {"coding": [{"system": SYSTEM, "code": "a"}, {"system": SYSTEM, "code": "b"}]},
        {"coding": [SECRET]},
        {"coding": [{"system": SYSTEM}]},
        {"coding": [{"system": "relative", "code": SECRET}]},
        {"coding": [{"system": SYSTEM, "code": "a|b"}]},
    ],
)
def test_step_5_exactly_one_coding(code: object) -> None:
    assert refused(resource(code=code)).text == CODE


@pytest.mark.smart("SMART-APPSTATE-05")
@pytest.mark.parametrize(
    "subject",
    [
        SECRET,
        {"reference": "Patient/a"},
        {"reference": f"https://other.example.org/r4/Patient/{SECRET}"},
        {"reference": f"{BASE}/Observation/o1"},
        {"reference": f"{BASE}/Patient/a/_history/1"},
        {"reference": f"{BASE}/Patient/{SECRET}!"},
        {"reference": 1},
        {"reference": f"{BASE}/Patient/a", "display": SECRET},
    ],
)
def test_step_6_absolute_supported_subject(subject: object) -> None:
    assert refused(resource(subject=subject)).text == SUBJECT


@pytest.mark.parametrize("kind", sorted(APP_STATE_SUBJECT_TYPES))
def test_step_6_every_required_subject_type(kind: str) -> None:
    assert check(resource(subject={"reference": f"{BASE}/{kind}/x-1"})).subject  # type: ignore[attr-defined]


@pytest.mark.smart("SMART-APPSTATE-06")
@pytest.mark.parametrize(
    "extension",
    [
        SECRET,
        [SECRET],
        [{"url": "https://a.example.org/x"}],
        [{"url": "https://a.example.org/x", "valueBoolean": True}],
        [{"url": "https://a.example.org/x", "valueString": 1}],
        [{"url": "relative", "valueString": SECRET}],
        [{"valueString": SECRET, "id": "e1"}],
        [{"url": "https://a.example.org/x", "valueString": "v", "extension": []}],
    ],
)
def test_step_7_text_extensions(extension: object) -> None:
    assert refused(resource(extension=extension)).text == EXTENSION


def test_step_7_broader_value_types_when_allowed() -> None:
    body = resource(extension=[{"url": "https://a.example.org/x", "valueBoolean": True}])
    assert check(body, value_types=frozenset({"valueString", "valueBoolean"}))


@pytest.mark.parametrize(
    ("key", "value", "ok"),
    [
        ("valueBoolean", True, True),
        ("valueBoolean", {"a": [1, 2, 3]}, False),
        ("valueBoolean", "true", False),
        ("valueInteger", -3, True),
        ("valueInteger", True, False),
        ("valueInteger", 1.5, False),
        ("valueUnsignedInt", -1, False),
        ("valuePositiveInt", 0, False),
        ("valuePositiveInt", 1, True),
        ("valueDecimal", 1.5, True),
        ("valueDecimal", "1.5", False),
        ("valueCode", "c", True),
        ("valueCode", ["c"], False),
        ("valueCoding", {"code": "c"}, True),
        ("valueCoding", "c", False),
    ],
)
def test_step_7_values_have_their_json_type(key: str, value: object, ok: bool) -> None:
    body = resource(extension=[{"url": "https://a.example.org/x", key: value}])
    types = frozenset({"valueString", key})
    if ok:
        assert check(body, value_types=types)
    else:
        assert refused(body, value_types=types).text == EXTENSION


def test_first_failure_wins() -> None:
    assert refused(resource(id="x", code=None, text="t")).text == ELEMENTS
    assert refused(resource(id="x", code=None)).text == CREATE_IDS


@pytest.mark.smart("SMART-APPSTATE-12")
def test_query_rules() -> None:
    subject = f"{BASE}/Patient/a"
    code, found = parse_query(
        [("code", f"{SYSTEM}|keys"), ("subject", subject)],
        base=BASE,
        subject_types=APP_STATE_SUBJECT_TYPES,
    )
    assert (str(code), found) == (f"{SYSTEM}|keys", subject)
    code, found = parse_query(
        [("subject:missing", "true"), ("code", f"{SYSTEM}|keys")],
        base=BASE,
        subject_types=APP_STATE_SUBJECT_TYPES,
    )
    assert found is None


@pytest.mark.parametrize(
    "pairs",
    [
        [],
        [("code", f"{SYSTEM}|keys")],
        [("subject", f"{BASE}/Patient/a")],
        [("code", f"{SYSTEM}|keys"), ("code", f"{SYSTEM}|x"), ("subject", f"{BASE}/Patient/a")],
        [("code", f"{SYSTEM}|keys"), ("subject", f"{BASE}/Patient/a"), ("_count", "1")],
        [("code", f"{SYSTEM}|keys"), ("subject", f"{BASE}/Patient/a"), ("subject:missing", "true")],
        [("code", f"{SYSTEM}|keys"), ("subject:missing", "false")],
        [("code", SECRET), ("subject", f"{BASE}/Patient/a")],
        [("code", f"{SYSTEM}|keys"), ("subject", f"Patient/{SECRET}")],
    ],
)
def test_query_rejections(pairs: list[tuple[str, str]]) -> None:
    with pytest.raises(RuleError) as caught:
        parse_query(pairs, base=BASE, subject_types=APP_STATE_SUBJECT_TYPES)
    assert (caught.value.status, caught.value.text) == (400, QUERY)


@pytest.mark.parametrize(
    ("value", "version"),
    [
        ('W/"3"', 3),
        ('"3"', 3),
        (' W/"12" ', 12),
        (None, None),
        ("*", None),
        ("3", None),
        ('W/"x"', None),
        ('W/""', None),
        ('W/"3', None),
        ('W/"٣"', None),
    ],
)
def test_if_match(value: str | None, version: int | None) -> None:
    assert parse_if_match(value) == version
