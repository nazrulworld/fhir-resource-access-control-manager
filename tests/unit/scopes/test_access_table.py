"""Decision-table test for check_access (SC-003).

The expected outcome comes from an independent oracle built from the FR-011 table. It does not
reuse the implementation.
"""

from __future__ import annotations

import itertools
from typing import Final

import pytest

from fracm.scopes import AccessOutcome, Interaction, ScopeContext, check_access, parse_scopes

ORACLE: Final[dict[Interaction, str | None]] = {
    Interaction.CREATE: "c",
    Interaction.READ: "r",
    Interaction.VREAD: "r",
    Interaction.HISTORY_INSTANCE: "r",
    Interaction.UPDATE: "u",
    Interaction.PATCH: "u",
    Interaction.DELETE: "d",
    Interaction.SEARCH_TYPE: "s",
    Interaction.SEARCH_SYSTEM: "s",
    Interaction.HISTORY_TYPE: "s",
    Interaction.HISTORY_SYSTEM: "s",
    Interaction.OPERATION: None,
    Interaction.BATCH: None,
    Interaction.TRANSACTION: None,
}
SYSTEM_LEVEL: Final = {Interaction.SEARCH_SYSTEM, Interaction.HISTORY_SYSTEM}
PERMISSIONS: Final = ["c", "r", "u", "d", "s", "rs", "cud", "cruds"]
TYPES: Final = {"exact": "Observation", "wildcard": "*", "other": "Patient"}
CONSTRAINTS: Final = ["none", "one", "two-alternatives", "mixed"]


def scope_string(ctx: str, rtype: str, letters: str, constraint: str) -> str:
    base = f"{ctx}/{rtype}.{letters}"
    match constraint:
        case "none":
            return base
        case "one":
            return f"{base}?category=lab"
        case "two-alternatives":
            return f"{base}?category=lab {base}?category=vitals"
        case _:
            return f"{base}?category=lab {base}"


def expected(
    interaction: Interaction, letters: str, type_kind: str, constraint: str
) -> AccessOutcome:
    needed = ORACLE[interaction]
    if needed is None:
        return AccessOutcome.NOT_DETERMINABLE
    applies = type_kind == "wildcard" or (type_kind == "exact" and interaction not in SYSTEM_LEVEL)
    if not applies or needed not in letters:
        return AccessOutcome.DENY
    if constraint in {"one", "two-alternatives"}:
        return AccessOutcome.ALLOW_WITH_CONSTRAINTS
    return AccessOutcome.ALLOW


ROWS = list(
    itertools.product(list(ScopeContext), list(Interaction), PERMISSIONS, list(TYPES), CONSTRAINTS)
)


def test_table_is_large_enough() -> None:
    assert len(ROWS) >= 200


@pytest.mark.parametrize(("ctx", "interaction", "letters", "type_kind", "constraint"), ROWS)
def test_decision_table(
    ctx: ScopeContext,
    interaction: Interaction,
    letters: str,
    type_kind: str,
    constraint: str,
) -> None:
    granted = parse_scopes(scope_string(ctx.value, TYPES[type_kind], letters, constraint))
    assert not granted.errors
    resource_type = None if interaction in SYSTEM_LEVEL else "Observation"
    decision = check_access(
        granted, context=ctx, interaction=interaction, resource_type=resource_type
    )
    assert decision.outcome is expected(interaction, letters, type_kind, constraint)
    # A grant in one context never allows access in another.
    for other in ScopeContext:
        if other is not ctx and ORACLE[interaction] is not None:
            assert not check_access(
                granted, context=other, interaction=interaction, resource_type=resource_type
            )
