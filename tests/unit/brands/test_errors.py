"""Brand errors never expose brand values (feature 008 T001)."""

from __future__ import annotations

import pytest

from fracm.brands import (
    BrandAlreadyExists,
    BrandDataError,
    BrandError,
    BrandIfMatchRequired,
    BrandIssue,
    BrandNotFound,
    BrandPublicationError,
    BrandStoreConflict,
    BrandValidationError,
    BrandVersionConflict,
    BundleNotEmpty,
)
from fracm.errors import FracmError

SECRET = "https://secret-brand.example.org"
ISSUE = BrandIssue("identifier-duplicate", "/bundles/b/brands/x/identifiers/0", "duplicate")


@pytest.mark.parametrize(
    "error",
    [
        BrandDataError([ISSUE]),
        BrandValidationError([ISSUE]),
        BrandPublicationError([ISSUE]),
        BrandPublicationError(),
        BrandNotFound("brand", SECRET),
        BrandAlreadyExists("brand", SECRET),
        BrandVersionConflict("endpoint", SECRET),
        BrandIfMatchRequired("link", SECRET),
        BrandStoreConflict(),
        BundleNotEmpty(SECRET),
    ],
)
def test_errors_are_fracm_errors_without_values(error: BrandError) -> None:
    assert isinstance(error, FracmError)
    assert SECRET not in str(error)


def test_issue_errors_keep_issues_and_name_codes() -> None:
    error = BrandValidationError([ISSUE, ISSUE])
    assert error.issues == (ISSUE, ISSUE)
    assert "identifier-duplicate" in str(error)
    assert "2 issue(s)" in str(error)
    assert "none" in str(BrandPublicationError())


def test_entity_errors_keep_kind_and_id() -> None:
    error = BrandNotFound("brand", "gh")
    assert (error.kind, error.id) == ("brand", "gh")
    assert BundleNotEmpty("good-health").bundle_id == "good-health"
