"""Brand model value objects and enums (feature 008 T006, data-model.md §1)."""

from __future__ import annotations

import dataclasses

import pytest

from fracm.brands import (
    Brand,
    BrandCategory,
    DataAbsentReason,
    EndpointStatus,
    Portal,
)
from tests.support.brands import a_brand


def test_categories_are_the_value_set_with_displays() -> None:
    assert {c.value: c.display for c in BrandCategory} == {
        "prov": "Healthcare Provider",
        "ins": "Insurance Company",
        "laboratory": "Laboratory",
        "imaging": "Imaging Center",
        "pharmacy": "Pharmacy",
        "health-information-network": "Health Information Network",
        "health-data-aggregator": "Health Data Aggregator",
    }


def test_only_two_data_absent_reasons_exist() -> None:
    assert {r.value for r in DataAbsentReason} == {"asked-unknown", "asked-declined"}


def test_endpoint_statuses_are_the_six_fhir_codes() -> None:
    assert len(EndpointStatus) == 6
    assert EndpointStatus("entered-in-error") is EndpointStatus.ENTERED_IN_ERROR


def test_endpoint_ids_are_the_ordered_deduplicated_union() -> None:
    brand = a_brand(
        portals=(Portal(("b", "a")), Portal(("a", "c"))),
        extra_endpoints=("d", "b"),
    )
    assert brand.endpoint_ids == ("b", "a", "c", "d")
    assert a_brand(portals=()).endpoint_ids == ()


def test_entities_are_frozen() -> None:
    brand: Brand = a_brand()
    with pytest.raises(dataclasses.FrozenInstanceError):
        brand.name = "other"  # type: ignore[misc]
