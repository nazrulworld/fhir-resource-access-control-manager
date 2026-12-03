"""Add the administrator-only ``pre_authorized`` flag to clients (FR-025a).

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-03
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """Add ``fracm_client.pre_authorized``."""
    op.add_column(
        "fracm_client",
        sa.Column("pre_authorized", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )


def downgrade() -> None:
    """Drop ``fracm_client.pre_authorized``."""
    op.drop_column("fracm_client", "pre_authorized")
