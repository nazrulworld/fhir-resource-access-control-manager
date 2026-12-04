"""SMART App State, **experimental** (SMART App Launch v2.2.0 app-state.html; feature 006).

The SMART specification marks App State experimental; so is everything exported here. Apps
keep small pieces of state as FHIR ``Basic`` records, each tagged with an app-chosen code and
optionally tied to one subject. :class:`AppStateService` enforces the rules; records live in an
:class:`AppStateStore` (in memory, PostgreSQL via :class:`fracm.db.SqlAppStateStore`, or an
integrator's own store); :func:`app_state_router` serves the HTTP endpoint.
"""

from __future__ import annotations

from fracm.appstate.events import AppStateEvent, AppStateEventListener, AppStateEventType
from fracm.appstate.memory import InMemoryAppStateStore
from fracm.appstate.model import AppStateRecord, StateCode, StateCodeTrust, TrustContext
from fracm.appstate.router import app_state_router
from fracm.appstate.service import AppStateResult, AppStateService, CleanupReport
from fracm.appstate.store import AppStateStore
from fracm.appstate.trust import effective_trust

__all__ = [
    "AppStateEvent",
    "AppStateEventListener",
    "AppStateEventType",
    "AppStateRecord",
    "AppStateResult",
    "AppStateService",
    "AppStateStore",
    "CleanupReport",
    "InMemoryAppStateStore",
    "StateCode",
    "StateCodeTrust",
    "TrustContext",
    "app_state_router",
    "effective_trust",
]
