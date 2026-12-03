"""Resource servers and grant-administration indexes (feature 004, data-model.md §8).

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-03
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | None = None
depends_on: str | None = None

_TZ = sa.DateTime(timezone=True)

_INDEXES = (
    ("ix_fracm_access_token_user_id", "fracm_access_token", "user_id"),
    ("ix_fracm_access_token_client_id", "fracm_access_token", "client_id"),
    ("ix_fracm_refresh_family_user_id", "fracm_refresh_family", "user_id"),
    ("ix_fracm_refresh_family_client_id", "fracm_refresh_family", "client_id"),
    ("ix_fracm_consent_client_id", "fracm_consent", "client_id"),
)


def upgrade() -> None:
    """Create ``fracm_resource_server`` and the bulk-revocation indexes."""
    op.create_table(
        "fracm_resource_server",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("fhir_base_urls", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("credential_digest", sa.LargeBinary(), nullable=False),
        sa.Column("previous_digest", sa.LargeBinary(), nullable=True),
        sa.Column("previous_valid_until", _TZ, nullable=True),
        sa.Column("created_at", _TZ, nullable=False),
        sa.Column("updated_at", _TZ, nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "cardinality(fhir_base_urls) > 0",
            name=op.f("ck_fracm_resource_server_fhir_base_urls"),
        ),
        sa.CheckConstraint(
            "status IN ('active', 'disabled')", name=op.f("ck_fracm_resource_server_status")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_fracm_resource_server")),
        sa.UniqueConstraint(
            "credential_digest", name=op.f("uq_fracm_resource_server_credential_digest")
        ),
        sa.UniqueConstraint(
            "previous_digest", name=op.f("uq_fracm_resource_server_previous_digest")
        ),
    )
    for name, table, column in _INDEXES:
        op.create_index(name, table, [column])


def downgrade() -> None:
    """Drop the feature 004 objects."""
    for name, table, _ in reversed(_INDEXES):
        op.drop_index(name, table_name=table)
    op.drop_table("fracm_resource_server")
