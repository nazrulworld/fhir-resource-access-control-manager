"""User-access brands (feature 008, data-model.md §6).

Adds the brand store: one revision row, bundles, brands, endpoints and discovery links.

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-08
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | None = None
depends_on: str | None = None

_TZ = sa.DateTime(timezone=True)


def _bundle_fk(table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["bundle_id"],
        ["fracm_brand_bundle.id"],
        name=op.f(f"fk_{table}_bundle_id_fracm_brand_bundle"),
        ondelete="RESTRICT",
    )


def upgrade() -> None:
    """Create the ``fracm_brand_*`` tables and the revision row ``(1, 0, now())``."""
    op.create_table(
        "fracm_brand_state",
        sa.Column("id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("revision", sa.BigInteger(), nullable=False),
        sa.Column("changed_at", _TZ, nullable=False),
        sa.CheckConstraint("id = 1", name=op.f("ck_fracm_brand_state_single_row")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_fracm_brand_state")),
    )
    op.create_table(
        "fracm_brand_bundle",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("url", sa.Text(), nullable=True),
        sa.Column("resource_base", sa.Text(), nullable=True),
        sa.Column("changed_at", _TZ, nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_at", _TZ, nullable=False),
        sa.Column("updated_at", _TZ, nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_fracm_brand_bundle")),
        sa.UniqueConstraint("url", name=op.f("uq_fracm_brand_bundle_url")),
    )
    op.create_table(
        "fracm_brand",
        sa.Column("bundle_id", sa.String(length=64), nullable=False),
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("document", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_at", _TZ, nullable=False),
        sa.Column("updated_at", _TZ, nullable=False),
        _bundle_fk("fracm_brand"),
        sa.PrimaryKeyConstraint("bundle_id", "id", name=op.f("pk_fracm_brand")),
    )
    op.create_table(
        "fracm_brand_endpoint",
        sa.Column("bundle_id", sa.String(length=64), nullable=False),
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("served_base_url", sa.Text(), nullable=True),
        sa.Column("document", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_at", _TZ, nullable=False),
        sa.Column("updated_at", _TZ, nullable=False),
        _bundle_fk("fracm_brand_endpoint"),
        sa.PrimaryKeyConstraint("bundle_id", "id", name=op.f("pk_fracm_brand_endpoint")),
    )
    op.create_table(
        "fracm_brand_link",
        sa.Column("fhir_base_url", sa.Text(), nullable=False),
        sa.Column("bundle_id", sa.String(length=64), nullable=False),
        sa.Column("identifier_system", sa.Text(), nullable=True),
        sa.Column("identifier_value", sa.Text(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("updated_at", _TZ, nullable=False),
        _bundle_fk("fracm_brand_link"),
        sa.PrimaryKeyConstraint("fhir_base_url", name=op.f("pk_fracm_brand_link")),
    )
    op.execute(
        sa.text("INSERT INTO fracm_brand_state (id, revision, changed_at) VALUES (1, 0, now())")
    )


def downgrade() -> None:
    """Drop the ``fracm_brand_*`` tables."""
    for table in (
        "fracm_brand_link",
        "fracm_brand_endpoint",
        "fracm_brand",
        "fracm_brand_bundle",
        "fracm_brand_state",
    ):
        op.drop_table(table)
