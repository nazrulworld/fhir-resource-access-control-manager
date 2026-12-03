"""The introspection server that ``test_introspection_perf`` runs under uvicorn workers.

Each worker process calls :func:`create_app`, so everything it needs comes from the environment:

- ``FRACM_BENCH_DATABASE_URL``: the PostgreSQL database (already migrated and seeded);
- ``FRACM_BENCH_SIGNING_JWK``: the private JWK that signed the tokens being introspected;
- ``FRACM_BENCH_POOL_SIZE``: database connections per worker (default 10).
"""

from __future__ import annotations

import json
import os

from fastapi import FastAPI

from fracm.db import create_engine, session_provider
from fracm.keys import StaticKeyProvider
from fracm.server import smart_server
from fracm.storage.ports import SystemClock
from tests.support.authz import FakeAuthenticator, FakeDirectory
from tests.support.clients import AUTH, registry_settings

SETTINGS = registry_settings(introspection_endpoint=f"{AUTH}/introspect")


def create_app() -> FastAPI:
    """Build one worker's application (``uvicorn --factory``)."""
    pool = int(os.environ.get("FRACM_BENCH_POOL_SIZE", "10"))
    engine = create_engine(os.environ["FRACM_BENCH_DATABASE_URL"], pool_size=pool, max_overflow=0)
    server = smart_server(
        settings=SETTINGS,
        sessions=session_provider(engine),
        keys=StaticKeyProvider(json.loads(os.environ["FRACM_BENCH_SIGNING_JWK"])),
        authenticator=FakeAuthenticator(SystemClock()),  # type: ignore[arg-type]
        directory=FakeDirectory(),
    )
    app = FastAPI()
    for router in server.routers:
        app.include_router(router)
    return app
