"""App State value types (feature 006 data-model.md §1-§3)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from fracm.appstate.model import (
    AppStateRecord,
    StateCode,
    StateCodeTrust,
    TrustContext,
    origin_of,
)

A = "https://a.example.org"
NOW = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)
P, U, G = TrustContext.PATIENT, TrustContext.USER, TrustContext.GLOBAL


@pytest.mark.parametrize(
    ("uri", "origin"),
    [
        ("https://a.example.org/x", A),
        ("HTTPS://A.Example.org:443/x", A),
        ("https://a.example.org:8443", "https://a.example.org:8443"),
        ("http://localhost:80/app", "http://localhost"),
        ("urn:example:x", None),
        ("ftp://a.example.org", None),
        ("https://user@a.example.org", None),
        ("https://a.example.org:99999", None),
        ("/relative", None),
        ("http://[::1]:8080/cb", "http://[::1]:8080"),
        ("https://[2001:DB8::1]:443/x", "https://[2001:db8::1]"),
    ],
)
def test_origin_of(uri: str, origin: str | None) -> None:
    assert origin_of(uri) == origin


def test_state_code_parse_and_render() -> None:
    code = StateCode.parse(f"{A}|display-preferences")
    assert (code.system, code.code) == (A, "display-preferences")
    assert str(code) == f"{A}|display-preferences"
    assert StateCode.parse("urn:example:app|x").system == "urn:example:app"


@pytest.mark.parametrize(
    "value", ["no-bar", f"{A}|", "|x", "relative|x", f"{A}|a|b", "urn:|x", "https:|x"]
)
def test_state_code_rejections(value: str) -> None:
    with pytest.raises(ValueError, match="state code"):
        StateCode.parse(value)


def test_exact_trust() -> None:
    trust = StateCodeTrust(f"{A}/codes", None, "keys", frozenset({P}))
    assert trust.matches(StateCode(f"{A}/codes", "keys"), P)
    assert not trust.matches(StateCode(f"{A}/codes", "keys"), U)
    assert not trust.matches(StateCode(f"{A}/codes", "other"), P)
    assert not trust.matches(StateCode(f"{A}/other", "keys"), P)
    any_code = StateCodeTrust(A, None, None, frozenset({G}))
    assert any_code.matches(StateCode(A, "hospital-config"), G)


def test_origin_trust() -> None:
    trust = StateCodeTrust(None, A, None, frozenset({P, U}))
    for system in (A, f"{A}/", f"{A}/apps/x", "https://A.example.org:443/x"):
        assert trust.matches(StateCode(system, "k"), U), system
    for system in (
        "https://a.example.org.evil.com",
        "https://a.example.org:8443/x",
        "http://a.example.org/x",
        "urn:a.example.org:x",
    ):
        assert not trust.matches(StateCode(system, "k"), U), system
    assert not trust.matches(StateCode(A, "k"), G)


@pytest.mark.parametrize(
    ("args", "message"),
    [
        ((None, None, None, frozenset({P})), "exactly one"),
        ((A, A, None, frozenset({P})), "exactly one"),
        (("relative", None, None, frozenset({P})), "absolute URI"),
        ((f"{A}|x", None, None, frozenset({P})), "absolute URI"),
        ((None, f"{A}/path", None, frozenset({P})), "normalised origin"),
        ((None, "https://A.example.org", None, frozenset({P})), "normalised origin"),
        ((A, None, "", frozenset({P})), "code must"),
        ((A, None, "a|b", frozenset({P})), "code must"),
        ((A, None, None, frozenset[TrustContext]()), "contexts"),
    ],
)
def test_trust_rejections(args: tuple[object, ...], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        StateCodeTrust(*args)  # type: ignore[arg-type]


def test_trust_json_round_trip() -> None:
    for trust in (
        StateCodeTrust(A, None, "k", frozenset({P, G})),
        StateCodeTrust(None, A, None, frozenset({U})),
    ):
        assert StateCodeTrust.from_json(trust.to_json()) == trust
    assert StateCodeTrust(A, None, None, frozenset({U, P})).to_json() == {
        "contexts": ["patient", "user"],
        "system": A,
    }


@pytest.mark.parametrize(
    "data",
    [
        {"system": A},
        {"system": A, "contexts": "patient"},
        {"system": 1, "contexts": ["patient"]},
        {"system": A, "contexts": ["nobody"]},
    ],
)
def test_trust_json_rejections(data: dict[str, object]) -> None:
    with pytest.raises(ValueError):  # noqa: PT011 - several messages
        StateCodeTrust.from_json(data)  # type: ignore[arg-type]


def test_record() -> None:
    record = AppStateRecord(
        "abc-1.2", 3, StateCode(A, "k"), f"{A}/fhir/Patient/p1", {"secret": "v"}, NOW
    )
    assert record.etag == 'W/"3"'
    text = repr(record)
    assert "secret" not in text
    assert "Patient/p1" not in text
    assert "abc-1.2" in text
    with pytest.raises(ValueError, match="FHIR id"):
        AppStateRecord("a/b", 1, StateCode(A, "k"), None, {}, NOW)
    with pytest.raises(ValueError, match="FHIR id"):
        AppStateRecord("x" * 65, 1, StateCode(A, "k"), None, {}, NOW)
    with pytest.raises(ValueError, match="starts at 1"):
        AppStateRecord("a", 0, StateCode(A, "k"), None, {}, NOW)


def test_ipv6_origins_are_valid_trust_origins() -> None:
    origin = origin_of("http://[::1]:8080/cb")
    assert origin is not None
    trust = StateCodeTrust(None, origin, None, frozenset({P}))
    assert trust.matches(StateCode("http://[::1]:8080/state", "k"), P)
