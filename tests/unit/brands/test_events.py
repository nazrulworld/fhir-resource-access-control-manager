"""Brand events (feature 008 T010; research R13)."""

from __future__ import annotations

import logging

import pytest

from fracm.brands import (
    BrandDataChanged,
    BrandEvent,
    BrandIssue,
    BrandPublicationFailed,
    BrandPublished,
)
from fracm.brands.events import dispatch
from tests.support.brands import Recorder

pytestmark = pytest.mark.anyio
EVENTS: list[BrandEvent] = [
    BrandPublished(1, ("good-health",)),
    BrandPublicationFailed((BrandIssue("identifier-duplicate", "/bundles/b/brands/x", "dup"),)),
    BrandDataChanged("brand", "good-health", "gh", "updated", "admin-1"),
]


class Broken:
    async def __call__(self, event: BrandEvent) -> None:
        del event
        msg = "https://secret.example.org"
        raise RuntimeError(msg)


async def test_listener_failures_are_isolated(caplog: pytest.LogCaptureFixture) -> None:
    recorder = Recorder()
    with caplog.at_level(logging.WARNING, "fracm.brands"):
        for event in EVENTS:
            await dispatch([Broken(), recorder], event)
    assert recorder.events == EVENTS
    assert "Broken" in caplog.text
    assert "RuntimeError" in caplog.text
    assert "secret" not in caplog.text


@pytest.mark.parametrize("event", EVENTS)
def test_events_carry_no_brand_values(event: BrandEvent) -> None:
    text = repr(event)
    for value in ("Good Health", "https://", "goodhealth.example.org"):
        assert value not in text
