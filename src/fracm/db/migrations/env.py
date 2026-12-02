"""Alembic environment for fracm's own tables.

fracm uses its own version table, ``fracm_alembic_version``, and only considers tables named
``fracm_*``, so it can share a database, and even an Alembic setup, with the integrator's
application. Run migrations with :func:`fracm.db.upgrade` or ``python -m fracm.db upgrade``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from alembic import context

from fracm.db.tables import metadata

if TYPE_CHECKING:
    from sqlalchemy.engine import Connection

VERSION_TABLE = "fracm_alembic_version"


def include_name(name: str | None, type_: str, parent_names: object) -> bool:
    """Only compare fracm's own tables during autogenerate and ``alembic check``."""
    del parent_names
    if type_ == "table":
        return name is not None and name.startswith("fracm_")
    return True


def run_migrations(connection: Connection) -> None:
    """Run migrations on an already-open synchronous connection."""
    context.configure(
        connection=connection,
        target_metadata=metadata,
        version_table=VERSION_TABLE,
        include_name=include_name,
        compare_type=True,
        compare_server_default=True,
    )
    with context.begin_transaction():
        context.run_migrations()


_connection = context.config.attributes.get("connection")
if _connection is None:  # pragma: no cover - only reached when misused via the alembic CLI
    msg = "run fracm migrations with fracm.db.upgrade() or `python -m fracm.db upgrade`"
    raise RuntimeError(msg)
run_migrations(_connection)
