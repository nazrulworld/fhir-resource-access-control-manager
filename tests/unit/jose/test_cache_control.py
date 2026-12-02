from __future__ import annotations

from datetime import UTC, datetime
from email.utils import format_datetime

import pytest
from hypothesis import given
from hypothesis import strategies as st

from fracm.jose import lifetime_from_headers

NOW = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)


def life(headers: dict[str, str], default: int = 300, maximum: int = 3600) -> int:
    return lifetime_from_headers(headers, now=NOW, default=default, maximum=maximum)


@pytest.mark.parametrize(
    ("headers", "expected"),
    [
        ({"Cache-Control": "max-age=600"}, 600),
        ({"cache-control": "PRIVATE, Max-Age=60"}, 60),
        ({"Cache-Control": 'max-age="120"'}, 120),
        ({"Cache-Control": "no-store"}, 0),
        ({"Cache-Control": "no-cache, max-age=600"}, 0),
        ({"Cache-Control": "max-age=abc"}, 300),
        ({"Cache-Control": "max-age"}, 300),
        ({"Cache-Control": "max-age=99999"}, 3600),
        ({"Cache-Control": "public"}, 300),
        ({"Expires": format_datetime(datetime(2026, 12, 2, 12, 10, tzinfo=UTC), usegmt=True)}, 600),
        ({"Expires": format_datetime(datetime(2026, 12, 2, 11, 0, tzinfo=UTC), usegmt=True)}, 0),
        ({"Expires": "not a date"}, 300),
        ({}, 300),
    ],
)
def test_lifetimes(headers: dict[str, str], expected: int) -> None:
    assert life(headers) == expected


@given(
    st.dictionaries(
        st.sampled_from(["Cache-Control", "Expires", "X-Other"]), st.text(max_size=40), max_size=3
    ),
    st.integers(min_value=0, max_value=10_000),
    st.integers(min_value=0, max_value=10_000),
)
def test_always_within_bounds(headers: dict[str, str], default: int, maximum: int) -> None:
    assert 0 <= life(headers, default, maximum) <= maximum
