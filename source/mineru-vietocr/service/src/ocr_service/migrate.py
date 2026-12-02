from __future__ import annotations

import asyncio

from .database import apply_migrations
from .settings import get_settings


async def run() -> None:
    settings = get_settings()
    await apply_migrations(settings.database_url, settings.migrations_dir)


def main() -> None:
    asyncio.run(run())


if __name__ == "__main__":
    main()
