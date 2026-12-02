# pyright: reportPrivateUsage=false
"""Check that the static resource-type tables match the installed ``fhir.resources``.

If this fails after upgrading fhir.resources, run ``uv run python tools/gen_resource_types.py``.
"""

from __future__ import annotations

import importlib
import importlib.util
import pkgutil

import pytest

from fracm.fhir import registry as rt

pytestmark = pytest.mark.skipif(
    importlib.util.find_spec("fhir.resources") is None,
    reason="fhir.resources is not installed; drift check skipped",
)

ABSTRACT = {"Resource", "DomainResource", "CanonicalResource", "MetadataResource"}


def concrete_resource_names(package: str) -> frozenset[str]:
    base = importlib.import_module(package)
    resource_cls: type = importlib.import_module(f"{package}.resource").Resource
    names: set[str] = set()
    for info in pkgutil.iter_modules(base.__path__):
        if info.ispkg:
            continue
        module = importlib.import_module(f"{package}.{info.name}")
        names.update(
            value.__name__
            for value in vars(module).values()
            if isinstance(value, type)
            and issubclass(value, resource_cls)
            and value.__module__ == module.__name__
        )
    return frozenset(names - ABSTRACT)


def test_r5_table_matches_fhir_resources() -> None:
    assert concrete_resource_names("fhir.resources") == rt._R5


def test_r4b_table_matches_fhir_resources() -> None:
    assert concrete_resource_names("fhir.resources.R4B") == rt._R4B


def test_r4_is_r4b_plus_401_only() -> None:
    assert rt._R4_0_1_ONLY.isdisjoint(rt._R4B)
    assert rt._R4 == rt._R4B | rt._R4_0_1_ONLY
    assert len(rt._R4_0_1_ONLY) == 18
