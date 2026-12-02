"""Command-line entry point: ``python -m fracm.db {upgrade,downgrade,check}``.

The database URL comes from ``--url`` or the ``FRACM_DATABASE_URL`` environment variable.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys

from fracm.db.migrate import MigrationDriftError, check, downgrade, upgrade
from fracm.db.session import create_engine


async def _main(command: str, url: str, revision: str) -> None:
    engine = create_engine(url)
    try:
        if command == "upgrade":
            await upgrade(engine, revision)
        elif command == "downgrade":
            await downgrade(engine, revision)
        else:
            await check(engine)
    finally:
        await engine.dispose()


def main(argv: list[str] | None = None) -> int:
    """Run the CLI and return the process exit code."""
    parser = argparse.ArgumentParser(prog="python -m fracm.db", description=__doc__)
    parser.add_argument("command", choices=["upgrade", "downgrade", "check"])
    parser.add_argument("revision", nargs="?", default=None)
    parser.add_argument("--url", default=os.environ.get("FRACM_DATABASE_URL"))
    args = parser.parse_args(argv)
    if not args.url:
        parser.error("set --url or FRACM_DATABASE_URL")
    revision = args.revision or ("head" if args.command == "upgrade" else "base")
    try:
        asyncio.run(_main(args.command, args.url, revision))
    except MigrationDriftError as exc:
        print(f"schema drift detected: {exc}", file=sys.stderr)
        return 1
    print(f"fracm.db {args.command}: ok")
    return 0


if __name__ == "__main__":  # pragma: no cover - exercised through main() in tests
    raise SystemExit(main())
