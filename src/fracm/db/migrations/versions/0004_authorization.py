"""Create the authorization server tables (feature 003, data-model.md §3).

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-03
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | None = None
depends_on: str | None = None

_TZ = sa.DateTime(timezone=True)
_JSONB = postgresql.JSONB(astext_type=sa.Text())


def _client_fk(table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["client_id"],
        ["fracm_client.client_id"],
        name=op.f(f"fk_{table}_client_id_fracm_client"),
        ondelete="CASCADE",
    )


def upgrade() -> None:
    """Create the eleven feature 003 tables and their indexes."""
    op.create_table(
        "fracm_signing_key",
        sa.Column("kid", sa.Text(), nullable=False),
        sa.Column("alg", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("public_jwk", _JSONB, nullable=False),
        sa.Column("encrypted_private_key", sa.LargeBinary(), nullable=False),
        sa.Column("nonce", sa.LargeBinary(), nullable=False),
        sa.Column("master_key_id", sa.Text(), nullable=False),
        sa.Column("created_at", _TZ, nullable=False),
        sa.Column("activated_at", _TZ, nullable=True),
        sa.Column("demoted_at", _TZ, nullable=True),
        sa.Column("retire_after", _TZ, nullable=True),
        sa.CheckConstraint(
            "status IN ('next', 'active', 'retiring', 'retired')",
            name=op.f("ck_fracm_signing_key_status"),
        ),
        sa.PrimaryKeyConstraint("kid", name=op.f("pk_fracm_signing_key")),
    )
    op.create_index(
        "uq_fracm_signing_key_one_active",
        "fracm_signing_key",
        ["status"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
    )
    op.create_table(
        "fracm_auth_session",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("session_digest", sa.LargeBinary(), nullable=False),
        sa.Column("user_id", sa.Text(), nullable=False),
        sa.Column("auth_time", _TZ, nullable=False),
        sa.Column("amr", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.Column("created_at", _TZ, nullable=False),
        sa.Column("last_seen", _TZ, nullable=False),
        sa.Column("idle_expires_at", _TZ, nullable=False),
        sa.Column("expires_at", _TZ, nullable=False),
        sa.Column("ended_at", _TZ, nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_fracm_auth_session")),
        sa.UniqueConstraint("session_digest", name=op.f("uq_fracm_auth_session_session_digest")),
    )
    op.create_table(
        "fracm_authorization_transaction",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("browser_digest", sa.LargeBinary(), nullable=False),
        sa.Column("client_id", sa.Text(), nullable=False),
        sa.Column("request", _JSONB, nullable=False),
        sa.Column("granted_scopes", sa.Text(), nullable=True),
        sa.Column("context", _JSONB, nullable=True),
        sa.Column("user_id", sa.Text(), nullable=True),
        sa.Column("session_id", sa.Uuid(), nullable=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("created_at", _TZ, nullable=False),
        sa.Column("expires_at", _TZ, nullable=False),
        sa.CheckConstraint(
            "status IN ('pending', 'authenticated', 'context-ready', 'completed', 'denied')",
            name=op.f("ck_fracm_authorization_transaction_status"),
        ),
        _client_fk("fracm_authorization_transaction"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_fracm_authorization_transaction")),
    )
    op.create_index(
        "ix_fracm_authorization_transaction_expires",
        "fracm_authorization_transaction",
        ["expires_at"],
    )
    op.create_table(
        "fracm_launch",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("launch_digest", sa.LargeBinary(), nullable=False),
        sa.Column("client_id", sa.Text(), nullable=False),
        sa.Column("user_id", sa.Text(), nullable=True),
        sa.Column("context", _JSONB, nullable=False),
        sa.Column("created_at", _TZ, nullable=False),
        sa.Column("expires_at", _TZ, nullable=False),
        sa.Column("used_at", _TZ, nullable=True),
        _client_fk("fracm_launch"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_fracm_launch")),
        sa.UniqueConstraint("launch_digest", name=op.f("uq_fracm_launch_launch_digest")),
    )
    op.create_table(
        "fracm_authorization_code",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("code_digest", sa.LargeBinary(), nullable=False),
        sa.Column("client_id", sa.Text(), nullable=False),
        sa.Column("redirect_uri", sa.Text(), nullable=False),
        sa.Column("code_challenge", sa.Text(), nullable=False),
        sa.Column("aud", sa.Text(), nullable=False),
        sa.Column("scopes", sa.Text(), nullable=False),
        sa.Column("requested_syntax", sa.Text(), nullable=True),
        sa.Column("context", _JSONB, nullable=False),
        sa.Column("user_id", sa.Text(), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("auth_time", _TZ, nullable=False),
        sa.Column("nonce", sa.Text(), nullable=True),
        sa.Column("created_at", _TZ, nullable=False),
        sa.Column("expires_at", _TZ, nullable=False),
        sa.Column("used_at", _TZ, nullable=True),
        _client_fk("fracm_authorization_code"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_fracm_authorization_code")),
        sa.UniqueConstraint("code_digest", name=op.f("uq_fracm_authorization_code_code_digest")),
    )
    op.create_table(
        "fracm_access_token",
        sa.Column("jti", sa.Text(), nullable=False),
        sa.Column("client_id", sa.Text(), nullable=False),
        sa.Column("user_id", sa.Text(), nullable=True),
        sa.Column("aud", sa.Text(), nullable=False),
        sa.Column("scopes", sa.Text(), nullable=False),
        sa.Column("context", _JSONB, nullable=False),
        sa.Column("issued_at", _TZ, nullable=False),
        sa.Column("expires_at", _TZ, nullable=False),
        sa.Column("revoked_at", _TZ, nullable=True),
        sa.Column("code_id", sa.Uuid(), nullable=True),
        sa.Column("refresh_family_id", sa.Uuid(), nullable=True),
        sa.PrimaryKeyConstraint("jti", name=op.f("pk_fracm_access_token")),
    )
    op.create_index("ix_fracm_access_token_code_id", "fracm_access_token", ["code_id"])
    op.create_index(
        "ix_fracm_access_token_refresh_family_id", "fracm_access_token", ["refresh_family_id"]
    )
    op.create_index("ix_fracm_access_token_expires_at", "fracm_access_token", ["expires_at"])
    op.create_table(
        "fracm_refresh_family",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("client_id", sa.Text(), nullable=False),
        sa.Column("user_id", sa.Text(), nullable=False),
        sa.Column("aud", sa.Text(), nullable=False),
        sa.Column("scopes", sa.Text(), nullable=False),
        sa.Column("requested_syntax", sa.Text(), nullable=True),
        sa.Column("context", _JSONB, nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=True),
        sa.Column("code_id", sa.Uuid(), nullable=False),
        sa.Column("auth_time", _TZ, nullable=False),
        sa.Column("nonce", sa.Text(), nullable=True),
        sa.Column("created_at", _TZ, nullable=False),
        sa.Column("absolute_expires_at", _TZ, nullable=False),
        sa.Column("revoked_at", _TZ, nullable=True),
        sa.CheckConstraint(
            "kind IN ('offline', 'online')", name=op.f("ck_fracm_refresh_family_kind")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_fracm_refresh_family")),
    )
    op.create_index("ix_fracm_refresh_family_code_id", "fracm_refresh_family", ["code_id"])
    op.create_index("ix_fracm_refresh_family_session_id", "fracm_refresh_family", ["session_id"])
    op.create_table(
        "fracm_refresh_token",
        sa.Column("token_digest", sa.LargeBinary(), nullable=False),
        sa.Column("family_id", sa.Uuid(), nullable=False),
        sa.Column("issued_at", _TZ, nullable=False),
        sa.Column("idle_expires_at", _TZ, nullable=False),
        sa.Column("rotated_at", _TZ, nullable=True),
        sa.ForeignKeyConstraint(
            ["family_id"],
            ["fracm_refresh_family.id"],
            name=op.f("fk_fracm_refresh_token_family_id_fracm_refresh_family"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("token_digest", name=op.f("pk_fracm_refresh_token")),
    )
    op.create_table(
        "fracm_client_assertion_jti",
        sa.Column("client_id", sa.Text(), nullable=False),
        sa.Column("jti", sa.Text(), nullable=False),
        sa.Column("expires_at", _TZ, nullable=False),
        sa.PrimaryKeyConstraint("client_id", "jti", name=op.f("pk_fracm_client_assertion_jti")),
    )
    op.create_index(
        "ix_fracm_client_assertion_jti_expires_at", "fracm_client_assertion_jti", ["expires_at"]
    )
    op.create_table(
        "fracm_consent",
        sa.Column("user_id", sa.Text(), nullable=False),
        sa.Column("client_id", sa.Text(), nullable=False),
        sa.Column("scopes", sa.Text(), nullable=False),
        sa.Column("granted_at", _TZ, nullable=False),
        sa.Column("expires_at", _TZ, nullable=False),
        _client_fk("fracm_consent"),
        sa.PrimaryKeyConstraint("user_id", "client_id", name=op.f("pk_fracm_consent")),
    )


def downgrade() -> None:
    """Drop the feature 003 tables."""
    for table in (
        "fracm_consent",
        "fracm_client_assertion_jti",
        "fracm_refresh_token",
        "fracm_refresh_family",
        "fracm_access_token",
        "fracm_authorization_code",
        "fracm_launch",
        "fracm_authorization_transaction",
        "fracm_auth_session",
        "fracm_signing_key",
    ):
        op.drop_table(table)
