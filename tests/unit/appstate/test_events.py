"""App State events (feature 006 FR-017)."""

from __future__ import annotations

import logging
from datetime import UTC, datetime

import pytest

from fracm.appstate.events import AppStateEvent, AppStateEventType, dispatch

pytestmark = pytest.mark.anyio
EVENT = AppStateEvent(AppStateEventType.CREATED, datetime(2026, 12, 3, tzinfo=UTC), "create")


class Recorder:
    def __init__(self) -> None:
        self.events: list[AppStateEvent] = []

    async def on_event(self, event: AppStateEvent) -> None:
        self.events.append(event)


class Broken:
    async def on_event(self, event: AppStateEvent) -> None:
        del event
        msg = "secret-value-in-message"
        raise RuntimeError(msg)


async def test_listener_failures_are_isolated(caplog: pytest.LogCaptureFixture) -> None:
    recorder = Recorder()
    with caplog.at_level(logging.WARNING, "fracm.appstate"):
        await dispatch([Broken(), recorder], EVENT)
    assert recorder.events == [EVENT]
    assert "Broken" in caplog.text
    assert "RuntimeError" in caplog.text
    assert "secret-value-in-message" not in caplog.text
