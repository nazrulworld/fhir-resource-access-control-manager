"""Create the client registry table.

Revision ID: 0001
Revises:
Create Date: 2026-12-02
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | None = None
depends_on: str | None = None

_TZ = sa.DateTime(timezone=True)


def upgrade() -> None:
    """Create ``fracm_client``."""
    op.create_table(
        "fracm_client",
        sa.Column("client_id", sa.Text(), nullable=False),
        sa.Column("client_type", sa.Text(), nullable=False),
        sa.Column("token_endpoint_auth_method", sa.Text(), nullable=False),
        sa.Column("grant_types", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.Column("redirect_uris", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.Column("launch_uri", sa.Text(), nullable=True),
        sa.Column("allowed_scopes", sa.Text(), nullable=False),
        sa.Column("allowed_audiences", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.Column("jwks_uri", sa.Text(), nullable=True),
        sa.Column("jwks", postgresql.JSONB(), nullable=True),
        sa.Column("token_endpoint_auth_signing_alg", sa.Text(), nullable=True),
        sa.Column("secret_verifier", sa.Text(), nullable=True),
        sa.Column("secret_expires_at", _TZ, nullable=True),
        sa.Column("previous_secret_verifier", sa.Text(), nullable=True),
        sa.Column("previous_secret_valid_until", _TZ, nullable=True),
        sa.Column("client_name", sa.Text(), nullable=True),
        sa.Column("metadata", postgresql.JSONB(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("origin", sa.Text(), nullable=False),
        sa.Column("created_at", _TZ, nullable=False),
        sa.Column("updated_at", _TZ, nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "client_type IN ('public', 'confidential-symmetric', 'confidential-asymmetric')",
            name=op.f("ck_fracm_client_client_type"),
        ),
        sa.CheckConstraint(
            "token_endpoint_auth_method IN "
            "('none', 'client_secret_basic', 'client_secret_post', 'private_key_jwt')",
            name=op.f("ck_fracm_client_auth_method"),
        ),
        sa.CheckConstraint("status IN ('active', 'disabled')", name=op.f("ck_fracm_client_status")),
        sa.CheckConstraint(
            "origin IN ('administrative', 'dynamic')", name=op.f("ck_fracm_client_origin")
        ),
        sa.CheckConstraint(
            "NOT (jwks IS NOT NULL AND jwks_uri IS NOT NULL)",
            name=op.f("ck_fracm_client_one_key_source"),
        ),
        sa.CheckConstraint("version >= 1", name=op.f("ck_fracm_client_version")),
        sa.PrimaryKeyConstraint("client_id", name=op.f("pk_fracm_client")),
    )
    op.create_index("ix_fracm_client_status_type", "fracm_client", ["status", "client_type"])
    op.create_index("ix_fracm_client_created", "fracm_client", ["created_at", "client_id"])


def downgrade() -> None:
    """Drop ``fracm_client``."""
    op.drop_index("ix_fracm_client_created", table_name="fracm_client")
    op.drop_index("ix_fracm_client_status_type", table_name="fracm_client")
    op.drop_table("fracm_client")
