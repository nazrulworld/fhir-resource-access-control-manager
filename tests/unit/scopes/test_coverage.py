"""Tests for the coverage relation between resource scopes (research R6)."""

from __future__ import annotations

import pytest

from fracm.scopes import Constraint, Permission, ResourceScope, ScopeContext

P, U = ScopeContext.PATIENT, ScopeContext.USER
A = Constraint("category", "a")
B = Constraint("code", "b")
A2 = Constraint("category", "other")


def rs(
    rtype: str = "Observation",
    letters: str = "rs",
    *constraints: Constraint,
    ctx: ScopeContext = P,
) -> ResourceScope:
    return ResourceScope(ctx, rtype, Permission.from_letters(letters), frozenset(constraints))


@pytest.mark.smart("SMART-SCOPES-05")
def test_wildcard_covers_any_type_but_not_reverse() -> None:
    assert rs("*").covers(rs("Observation"))
    assert rs("*").covers(rs("FutureResourceType"))
    assert not rs("Observation").covers(rs("*"))


@pytest.mark.parametrize(
    ("a", "b", "expected"),
    [
        (rs(), rs(), True),
        (rs(ctx=U), rs(), False),
        (rs("Patient"), rs(), False),
        (rs(letters="cruds"), rs(), True),
        (rs(letters="r"), rs(), False),
        (rs(), rs("Observation", "rs", A), True),
        (rs("Observation", "rs", A), rs(), False),
        (rs("Observation", "rs", A), rs("Observation", "rs", A, B), True),
        (rs("Observation", "rs", A, B), rs("Observation", "rs", A), False),
        (rs("Observation", "rs", A), rs("Observation", "rs", A2), False),
        (rs("*", "rs", A), rs("Observation", "rs", A), True),
    ],
)
def test_covers(a: ResourceScope, b: ResourceScope, expected: bool) -> None:
    assert a.covers(b) is expected
