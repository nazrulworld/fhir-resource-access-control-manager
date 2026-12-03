"""Guard events (FR-018; research R12)."""

from __future__ import annotations

import logging
from datetime import UTC, datetime

import pytest

from fracm.guard.errors import ReasonCode
from fracm.guard.events import GuardEvent, GuardEventType, dispatch

pytestmark = pytest.mark.anyio
EVENT = GuardEvent(
    GuardEventType.REFUSED,
    "https://ehr.example.org/r4",
    datetime(2026, 12, 3, tzinfo=UTC),
    reason=ReasonCode.NO_TOKEN,
)


class Recorder:
    def __init__(self) -> None:
        self.events: list[GuardEvent] = []

    async def on_event(self, event: GuardEvent) -> None:
        self.events.append(event)


class Broken:
    async def on_event(self, event: GuardEvent) -> None:
        del event
        msg = "boom"
        raise RuntimeError(msg)


async def test_dispatch_isolates_listener_failures(caplog: pytest.LogCaptureFixture) -> None:
    recorder = Recorder()
    with caplog.at_level(logging.WARNING, logger="fracm.guard"):
        await dispatch([Broken(), recorder], EVENT)
    assert recorder.events == [EVENT]
    assert "Broken" in caplog.text
    assert "refused" in caplog.text
