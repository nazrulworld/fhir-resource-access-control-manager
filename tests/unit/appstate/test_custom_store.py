"""An integrator's own App State store (feature 006 FR-018; T028).

fracm enforces every rule before calling the store, so a minimal store over a dict serves the
same endpoint and passes the store contract.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING

import pytest

from fracm.appstate import AppStateRecord, StateCode, StateCodeTrust, TrustContext
from tests.contract import test_app_state_store as contract
from tests.support.app_state import A_KEYS, B_KEYS, PATIENT_A, AppStateWorld

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from fracm.appstate import AppStateStore

pytestmark = pytest.mark.anyio


@dataclass
class DictStore:
    """A deliberately plain integrator store (no locks needed in a single event loop)."""

    rows: dict[str, AppStateRecord] = field(default_factory=dict[str, AppStateRecord])
    marks: dict[StateCode, datetime] = field(default_factory=dict[StateCode, datetime])

    async def create(self, record: AppStateRecord) -> None:
        self.rows[record.id] = record

    async def create_within(
        self,
        record: AppStateRecord,
        *,
        limit: int,
        trust: Sequence[StateCodeTrust],
        context: TrustContext,
    ) -> bool:
        # No await between the count and the insert: atomic in a single event loop.
        if self._count(record.subject, trust, context, record.fhir_base) >= limit:
            return False
        self.rows[record.id] = record
        return True

    async def search(
        self, code: StateCode, subject: str | None, *, fhir_base: str | None = None
    ) -> list[AppStateRecord]:
        return sorted(
            (r for r in self.rows.values() if r.code == code and _owned(r, subject, fhir_base)),
            key=lambda r: r.id,
        )

    async def get(self, record_id: str) -> AppStateRecord | None:
        return self.rows.get(record_id)

    async def update(self, record: AppStateRecord, *, expected_version: int) -> bool:
        current = self.rows.get(record.id)
        if current is None or current.version != expected_version:
            return False
        self.rows[record.id] = record
        return True

    async def delete(self, record_id: str, *, expected_version: int) -> bool:
        current = self.rows.get(record_id)
        if current is None or current.version != expected_version:
            return False
        del self.rows[record_id]
        return True

    async def count(
        self,
        subject: str | None,
        trust: Sequence[StateCodeTrust],
        context: TrustContext,
        *,
        fhir_base: str | None = None,
    ) -> int:
        return self._count(subject, trust, context, fhir_base)

    def _count(
        self,
        subject: str | None,
        trust: Sequence[StateCodeTrust],
        context: TrustContext,
        fhir_base: str | None,
    ) -> int:
        return sum(
            _owned(r, subject, fhir_base) and any(t.matches(r.code, context) for t in trust)
            for r in self.rows.values()
        )

    async def codes(self) -> list[StateCode]:
        return list({r.code for r in self.rows.values()})

    async def delete_code(self, code: StateCode) -> int:
        doomed = [i for i, r in self.rows.items() if r.code == code]
        for record_id in doomed:
            del self.rows[record_id]
        return len(doomed)

    async def orphans(self) -> Mapping[StateCode, datetime]:
        return dict(self.marks)

    async def mark_orphan(self, code: StateCode, since: datetime) -> None:
        self.marks.setdefault(code, since)

    async def clear_orphan(self, code: StateCode) -> None:
        self.marks.pop(code, None)


def _owned(record: AppStateRecord, subject: str | None, fhir_base: str | None) -> bool:
    if record.subject != subject:
        return False
    return subject is not None or record.fhir_base == fhir_base


@pytest.mark.parametrize(
    "scenario",
    [
        contract.test_create_get_and_search,
        contract.test_update_is_compare_and_set,
        contract.test_delete_is_compare_and_set,
        contract.test_count_with_exact_and_origin_trust,
        contract.test_count_matches_origins_as_trust_does,
        contract.test_global_records_are_scoped_by_fhir_base,
        contract.test_create_within_stops_at_the_limit,
        contract.test_codes_delete_code_and_orphans,
    ],
)
async def test_the_store_contract(scenario: object) -> None:
    store: AppStateStore = DictStore()
    await scenario(store)  # type: ignore[operator]


async def test_fracm_enforces_the_rules_over_any_store() -> None:
    store = DictStore()
    world = AppStateWorld(store=store)
    await world.register()
    service = world.service()
    system, _, code = A_KEYS.partition("|")
    body = json.dumps(
        {
            "resourceType": "Basic",
            "code": {"coding": [{"system": system, "code": code}]},
            "subject": {"reference": PATIENT_A},
        }
    ).encode()
    assert (await service.create(await world.token(), body)).status == 201
    intruder = await world.token(client_id="app-b")
    assert (
        await service.search(intruder, [("code", A_KEYS), ("subject", PATIENT_A)])
    ).status == 403
    foreign = body.replace(system.encode(), B_KEYS.split("|")[0].encode())
    assert (await service.create(intruder, foreign)).status == 201
    assert len(store.rows) == 2
