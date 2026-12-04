"""App State (feature 006, experimental, data-model.md §8).

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-03
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | None = None
depends_on: str | None = None

_TZ = sa.DateTime(timezone=True)


def upgrade() -> None:
    """Add ``fracm_client.app_state_trust``, ``fracm_app_state`` and ``fracm_app_state_orphan``."""
    op.add_column(
        "fracm_client",
        sa.Column(
            "app_state_trust",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
    )
    op.create_table(
        "fracm_app_state",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("code_system", sa.Text(), nullable=False),
        sa.Column("code_value", sa.Text(), nullable=False),
        sa.Column("subject", sa.Text(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("resource", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("last_updated", _TZ, nullable=False),
        sa.CheckConstraint("version >= 1", name=op.f("ck_fracm_app_state_version")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_fracm_app_state")),
    )
    op.create_index(
        "ix_fracm_app_state_code_subject",
        "fracm_app_state",
        ["code_system", "code_value", "subject"],
    )
    op.create_table(
        "fracm_app_state_orphan",
        sa.Column("code_system", sa.Text(), nullable=False),
        sa.Column("code_value", sa.Text(), nullable=False),
        sa.Column("orphaned_since", _TZ, nullable=False),
        sa.PrimaryKeyConstraint(
            "code_system", "code_value", name=op.f("pk_fracm_app_state_orphan")
        ),
    )


def downgrade() -> None:
    """Drop the feature 006 objects."""
    op.drop_table("fracm_app_state_orphan")
    op.drop_index("ix_fracm_app_state_code_subject", table_name="fracm_app_state")
    op.drop_table("fracm_app_state")
    op.drop_column("fracm_client", "app_state_trust")
