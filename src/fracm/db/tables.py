"""SQLAlchemy Core table definitions (data-model.md §2).

``metadata`` is public, so that integrators can include fracm's tables in their own Alembic
environment. All fracm tables are prefixed ``fracm_``.
"""

from __future__ import annotations

from sqlalchemy import (
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    MetaData,
    Table,
    Text,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB

__all__ = ["client", "initial_access_token", "metadata", "registration_access_token"]

metadata = MetaData(
    naming_convention={
        "ix": "ix_%(column_0_label)s",
        "uq": "uq_%(table_name)s_%(column_0_name)s",
        "ck": "ck_%(table_name)s_%(constraint_name)s",
        "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
        "pk": "pk_%(table_name)s",
    }
)

_TZ = DateTime(timezone=True)

client = Table(
    "fracm_client",
    metadata,
    Column("client_id", Text, primary_key=True),
    Column("client_type", Text, nullable=False),
    Column("token_endpoint_auth_method", Text, nullable=False),
    Column("grant_types", ARRAY(Text), nullable=False),
    Column("redirect_uris", ARRAY(Text), nullable=False),
    Column("launch_uri", Text),
    Column("allowed_scopes", Text, nullable=False),
    Column("allowed_audiences", ARRAY(Text), nullable=False),
    Column("jwks_uri", Text),
    Column("jwks", JSONB),
    Column("token_endpoint_auth_signing_alg", Text),
    Column("secret_verifier", Text),
    Column("secret_expires_at", _TZ),
    Column("previous_secret_verifier", Text),
    Column("previous_secret_valid_until", _TZ),
    Column("client_name", Text),
    Column("metadata", JSONB, nullable=False),
    Column("status", Text, nullable=False),
    Column("origin", Text, nullable=False),
    Column("created_at", _TZ, nullable=False),
    Column("updated_at", _TZ, nullable=False),
    Column("version", Integer, nullable=False),
    CheckConstraint(
        "client_type IN ('public', 'confidential-symmetric', 'confidential-asymmetric')",
        name="client_type",
    ),
    CheckConstraint(
        "token_endpoint_auth_method IN "
        "('none', 'client_secret_basic', 'client_secret_post', 'private_key_jwt')",
        name="auth_method",
    ),
    CheckConstraint("status IN ('active', 'disabled')", name="status"),
    CheckConstraint("origin IN ('administrative', 'dynamic')", name="origin"),
    CheckConstraint("NOT (jwks IS NOT NULL AND jwks_uri IS NOT NULL)", name="one_key_source"),
    CheckConstraint("version >= 1", name="version"),
)
Index("ix_fracm_client_status_type", client.c.status, client.c.client_type)
Index("ix_fracm_client_created", client.c.created_at, client.c.client_id)

registration_access_token = Table(
    "fracm_registration_access_token",
    metadata,
    Column(
        "client_id",
        Text,
        ForeignKey("fracm_client.client_id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column("token_digest", LargeBinary, nullable=False, unique=True),
    Column("issued_at", _TZ, nullable=False),
)

initial_access_token = Table(
    "fracm_initial_access_token",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("token_digest", LargeBinary, nullable=False, unique=True),
    Column("description", Text),
    Column("profile", Text, nullable=False),
    Column("max_uses", Integer, nullable=False, server_default=text("1")),
    Column("uses", Integer, nullable=False, server_default=text("0")),
    Column("expires_at", _TZ, nullable=False),
    Column("revoked_at", _TZ),
    Column("created_at", _TZ, nullable=False),
    Column("created_by", Text),
    CheckConstraint("max_uses >= 1", name="max_uses"),
    CheckConstraint("uses >= 0", name="uses"),
)
