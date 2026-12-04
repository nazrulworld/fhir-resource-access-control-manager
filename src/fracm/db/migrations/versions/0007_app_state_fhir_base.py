"""App State records remember their FHIR base (feature 006, experimental).

Global records are scoped to the FHIR endpoint they were created through. Rows stored before
this revision keep ``fhir_base`` NULL.

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-04
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """Add ``fracm_app_state.fhir_base``."""
    op.add_column("fracm_app_state", sa.Column("fhir_base", sa.Text(), nullable=True))


def downgrade() -> None:
    """Drop ``fracm_app_state.fhir_base``."""
    op.drop_column("fracm_app_state", "fhir_base")
