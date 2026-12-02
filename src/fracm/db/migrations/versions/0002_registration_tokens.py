"""Create the registration access token and initial access token tables.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-02
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | None = None
depends_on: str | None = None

_TZ = sa.DateTime(timezone=True)


def upgrade() -> None:
    """Create ``fracm_registration_access_token`` and ``fracm_initial_access_token``."""
    op.create_table(
        "fracm_registration_access_token",
        sa.Column("client_id", sa.Text(), nullable=False),
        sa.Column("token_digest", sa.LargeBinary(), nullable=False),
        sa.Column("issued_at", _TZ, nullable=False),
        sa.ForeignKeyConstraint(
            ["client_id"],
            ["fracm_client.client_id"],
            name=op.f("fk_fracm_registration_access_token_client_id_fracm_client"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("client_id", name=op.f("pk_fracm_registration_access_token")),
        sa.UniqueConstraint(
            "token_digest", name=op.f("uq_fracm_registration_access_token_token_digest")
        ),
    )
    op.create_table(
        "fracm_initial_access_token",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("token_digest", sa.LargeBinary(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("profile", sa.Text(), nullable=False),
        sa.Column("max_uses", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("uses", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("expires_at", _TZ, nullable=False),
        sa.Column("revoked_at", _TZ, nullable=True),
        sa.Column("created_at", _TZ, nullable=False),
        sa.Column("created_by", sa.Text(), nullable=True),
        sa.CheckConstraint("max_uses >= 1", name=op.f("ck_fracm_initial_access_token_max_uses")),
        sa.CheckConstraint("uses >= 0", name=op.f("ck_fracm_initial_access_token_uses")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_fracm_initial_access_token")),
        sa.UniqueConstraint(
            "token_digest", name=op.f("uq_fracm_initial_access_token_token_digest")
        ),
    )


def downgrade() -> None:
    """Drop both token tables."""
    op.drop_table("fracm_initial_access_token")
    op.drop_table("fracm_registration_access_token")
