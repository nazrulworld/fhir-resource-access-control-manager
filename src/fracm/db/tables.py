"""SQLAlchemy Core table definitions (data-model.md §2).

``metadata`` is public, so that integrators can include fracm's tables in their own Alembic
environment. All fracm tables are prefixed ``fracm_``.
"""

from __future__ import annotations

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    MetaData,
    PrimaryKeyConstraint,
    String,
    Table,
    Text,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB

__all__ = [
    "access_token",
    "app_state",
    "app_state_orphan",
    "auth_session",
    "authorization_code",
    "authorization_transaction",
    "brand",
    "brand_bundle",
    "brand_endpoint",
    "brand_link",
    "brand_state",
    "client",
    "client_assertion_jti",
    "consent",
    "initial_access_token",
    "launch",
    "metadata",
    "refresh_family",
    "refresh_token",
    "registration_access_token",
    "resource_server",
    "signing_key",
]

metadata = MetaData(
    naming_convention={
        "ix": "ix_%(column_0_label)s",
        "uq": "uq_%(table_name)s_%(column_0_name)s",
        "ck": "ck_%(table_name)s_%(constraint_name)s",
        "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
        "pk": "pk_%(table_name)s",
    }
)
"""SQLAlchemy metadata of every fracm table; pass it to Alembic or ``create_all`` in tests."""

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
    Column("pre_authorized", Boolean, nullable=False, server_default=text("false")),
    Column("app_state_trust", JSONB, nullable=False, server_default=text("'[]'::jsonb")),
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


def _client_fk() -> Column[str]:
    return Column(
        "client_id",
        Text,
        ForeignKey("fracm_client.client_id", ondelete="CASCADE"),
        nullable=False,
    )


# --- feature 003 (migration 0004) -------------------------------------------------------------

signing_key = Table(
    "fracm_signing_key",
    metadata,
    Column("kid", Text, primary_key=True),
    Column("alg", Text, nullable=False),
    Column("status", Text, nullable=False),
    Column("public_jwk", JSONB, nullable=False),
    Column("encrypted_private_key", LargeBinary, nullable=False),
    Column("nonce", LargeBinary, nullable=False),
    Column("master_key_id", Text, nullable=False),
    Column("created_at", _TZ, nullable=False),
    Column("activated_at", _TZ),
    Column("demoted_at", _TZ),
    Column("retire_after", _TZ),
    CheckConstraint("status IN ('next', 'active', 'retiring', 'retired')", name="status"),
)
Index(
    "uq_fracm_signing_key_one_active",
    signing_key.c.status,
    unique=True,
    postgresql_where=text("status = 'active'"),
)

auth_session = Table(
    "fracm_auth_session",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("session_digest", LargeBinary, nullable=False, unique=True),
    Column("user_id", Text, nullable=False),
    Column("auth_time", _TZ, nullable=False),
    Column("amr", ARRAY(Text), nullable=False),
    Column("created_at", _TZ, nullable=False),
    Column("last_seen", _TZ, nullable=False),
    Column("idle_expires_at", _TZ, nullable=False),
    Column("expires_at", _TZ, nullable=False),
    Column("ended_at", _TZ),
)

authorization_transaction = Table(
    "fracm_authorization_transaction",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("browser_digest", LargeBinary, nullable=False),
    _client_fk(),
    Column("request", JSONB, nullable=False),
    Column("granted_scopes", Text),
    Column("context", JSONB),
    Column("user_id", Text),
    Column("session_id", Uuid),
    Column("status", Text, nullable=False),
    Column("created_at", _TZ, nullable=False),
    Column("expires_at", _TZ, nullable=False),
    CheckConstraint(
        "status IN ('pending', 'authenticated', 'context-ready', 'completed', 'denied')",
        name="status",
    ),
)
Index("ix_fracm_authorization_transaction_expires", authorization_transaction.c.expires_at)

launch = Table(
    "fracm_launch",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("launch_digest", LargeBinary, nullable=False, unique=True),
    _client_fk(),
    Column("user_id", Text),
    Column("context", JSONB, nullable=False),
    Column("created_at", _TZ, nullable=False),
    Column("expires_at", _TZ, nullable=False),
    Column("used_at", _TZ),
)

authorization_code = Table(
    "fracm_authorization_code",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("code_digest", LargeBinary, nullable=False, unique=True),
    _client_fk(),
    Column("redirect_uri", Text, nullable=False),
    Column("code_challenge", Text, nullable=False),
    Column("aud", Text, nullable=False),
    Column("scopes", Text, nullable=False),
    Column("requested_syntax", Text),
    Column("context", JSONB, nullable=False),
    Column("user_id", Text, nullable=False),
    Column("session_id", Uuid, nullable=False),
    Column("auth_time", _TZ, nullable=False),
    Column("nonce", Text),
    Column("created_at", _TZ, nullable=False),
    Column("expires_at", _TZ, nullable=False),
    Column("used_at", _TZ),
)

access_token = Table(
    "fracm_access_token",
    metadata,
    Column("jti", Text, primary_key=True),
    Column("client_id", Text, nullable=False),
    Column("user_id", Text),
    Column("aud", Text, nullable=False),
    Column("scopes", Text, nullable=False),
    Column("context", JSONB, nullable=False),
    Column("issued_at", _TZ, nullable=False),
    Column("expires_at", _TZ, nullable=False),
    Column("revoked_at", _TZ),
    Column("code_id", Uuid),
    Column("refresh_family_id", Uuid),
)
Index("ix_fracm_access_token_code_id", access_token.c.code_id)
Index("ix_fracm_access_token_refresh_family_id", access_token.c.refresh_family_id)
Index("ix_fracm_access_token_expires_at", access_token.c.expires_at)
Index("ix_fracm_access_token_user_id", access_token.c.user_id)
Index("ix_fracm_access_token_client_id", access_token.c.client_id)

refresh_family = Table(
    "fracm_refresh_family",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("client_id", Text, nullable=False),
    Column("user_id", Text, nullable=False),
    Column("aud", Text, nullable=False),
    Column("scopes", Text, nullable=False),
    Column("requested_syntax", Text),
    Column("context", JSONB, nullable=False),
    Column("kind", Text, nullable=False),
    Column("session_id", Uuid),
    Column("code_id", Uuid, nullable=False),
    Column("auth_time", _TZ, nullable=False),
    Column("nonce", Text),
    Column("created_at", _TZ, nullable=False),
    Column("absolute_expires_at", _TZ, nullable=False),
    Column("revoked_at", _TZ),
    CheckConstraint("kind IN ('offline', 'online')", name="kind"),
)
Index("ix_fracm_refresh_family_code_id", refresh_family.c.code_id)
Index("ix_fracm_refresh_family_session_id", refresh_family.c.session_id)
Index("ix_fracm_refresh_family_user_id", refresh_family.c.user_id)
Index("ix_fracm_refresh_family_client_id", refresh_family.c.client_id)

refresh_token = Table(
    "fracm_refresh_token",
    metadata,
    Column("token_digest", LargeBinary, primary_key=True),
    Column(
        "family_id",
        Uuid,
        ForeignKey("fracm_refresh_family.id", ondelete="CASCADE"),
        nullable=False,
    ),
    Column("issued_at", _TZ, nullable=False),
    Column("idle_expires_at", _TZ, nullable=False),
    Column("rotated_at", _TZ),
)

client_assertion_jti = Table(
    "fracm_client_assertion_jti",
    metadata,
    Column("client_id", Text, nullable=False),
    Column("jti", Text, nullable=False),
    Column("expires_at", _TZ, nullable=False),
    PrimaryKeyConstraint("client_id", "jti"),
)
Index("ix_fracm_client_assertion_jti_expires_at", client_assertion_jti.c.expires_at)

consent = Table(
    "fracm_consent",
    metadata,
    Column("user_id", Text, nullable=False),
    _client_fk(),
    Column("scopes", Text, nullable=False),
    Column("granted_at", _TZ, nullable=False),
    Column("expires_at", _TZ, nullable=False),
    PrimaryKeyConstraint("user_id", "client_id"),
)
Index("ix_fracm_consent_client_id", consent.c.client_id)

resource_server = Table(
    "fracm_resource_server",
    metadata,
    Column("id", Text, primary_key=True),
    Column("name", Text, nullable=False),
    Column("fhir_base_urls", ARRAY(Text), nullable=False),
    Column("status", Text, nullable=False),
    Column("credential_digest", LargeBinary, nullable=False, unique=True),
    Column("previous_digest", LargeBinary, unique=True),
    Column("previous_valid_until", _TZ),
    Column("created_at", _TZ, nullable=False),
    Column("updated_at", _TZ, nullable=False),
    Column("version", Integer, nullable=False),
    CheckConstraint("cardinality(fhir_base_urls) > 0", name="fhir_base_urls"),
    CheckConstraint("status IN ('active', 'disabled')", name="status"),
)


# --- App State (feature 006, experimental, data-model.md §8) -----------------------------------

app_state = Table(
    "fracm_app_state",
    metadata,
    Column("id", String(64), primary_key=True),
    Column("code_system", Text, nullable=False),
    Column("code_value", Text, nullable=False),
    Column("subject", Text),
    Column("version", Integer, nullable=False),
    Column("resource", JSONB, nullable=False),
    Column("last_updated", _TZ, nullable=False),
    Column("fhir_base", Text),
    CheckConstraint("version >= 1", name="version"),
)
Index(
    "ix_fracm_app_state_code_subject",
    app_state.c.code_system,
    app_state.c.code_value,
    app_state.c.subject,
)

app_state_orphan = Table(
    "fracm_app_state_orphan",
    metadata,
    Column("code_system", Text, primary_key=True),
    Column("code_value", Text, primary_key=True),
    Column("orphaned_since", _TZ, nullable=False),
)

# --- user-access brands (feature 008, data-model.md §6) -----------------------------------------

brand_state = Table(
    "fracm_brand_state",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=False),
    Column("revision", BigInteger, nullable=False),
    Column("changed_at", _TZ, nullable=False),
    CheckConstraint("id = 1", name="single_row"),
)
"""One row holding the brand store revision; locked ``FOR UPDATE`` by every commit."""

brand_bundle = Table(
    "fracm_brand_bundle",
    metadata,
    Column("id", String(64), primary_key=True),
    Column("name", Text, nullable=False),
    Column("url", Text, unique=True),
    Column("resource_base", Text),
    Column("changed_at", _TZ, nullable=False),
    Column("version", Integer, nullable=False),
    Column("created_at", _TZ, nullable=False),
    Column("updated_at", _TZ, nullable=False),
)

brand = Table(
    "fracm_brand",
    metadata,
    Column(
        "bundle_id",
        String(64),
        ForeignKey("fracm_brand_bundle.id", ondelete="RESTRICT"),
        nullable=False,
    ),
    Column("id", String(64), nullable=False),
    Column("status", String(32), nullable=False),
    Column("document", JSONB, nullable=False),
    Column("version", Integer, nullable=False),
    Column("created_at", _TZ, nullable=False),
    Column("updated_at", _TZ, nullable=False),
    PrimaryKeyConstraint("bundle_id", "id"),
)

brand_endpoint = Table(
    "fracm_brand_endpoint",
    metadata,
    Column(
        "bundle_id",
        String(64),
        ForeignKey("fracm_brand_bundle.id", ondelete="RESTRICT"),
        nullable=False,
    ),
    Column("id", String(64), nullable=False),
    Column("status", String(32), nullable=False),
    Column("served_base_url", Text),
    Column("document", JSONB, nullable=False),
    Column("version", Integer, nullable=False),
    Column("created_at", _TZ, nullable=False),
    Column("updated_at", _TZ, nullable=False),
    PrimaryKeyConstraint("bundle_id", "id"),
)

brand_link = Table(
    "fracm_brand_link",
    metadata,
    Column("fhir_base_url", Text, primary_key=True),
    Column(
        "bundle_id",
        String(64),
        ForeignKey("fracm_brand_bundle.id", ondelete="RESTRICT"),
        nullable=False,
    ),
    Column("identifier_system", Text),
    Column("identifier_value", Text),
    Column("version", Integer, nullable=False),
    Column("updated_at", _TZ, nullable=False),
)
