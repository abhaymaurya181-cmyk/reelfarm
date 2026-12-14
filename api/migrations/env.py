"""Alembic runs migrations with the same async driver and URL as the API."""

import asyncio

from alembic import context
from sqlalchemy.ext.asyncio import create_async_engine

from reelfarm_api.config import settings
from reelfarm_api.models import Base

target_metadata = Base.metadata


def do_run(connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata)
    with context.begin_transaction():
        context.run_migrations()


async def run() -> None:
    engine = create_async_engine(settings.async_database_url)
    async with engine.connect() as conn:
        await conn.run_sync(do_run)
    await engine.dispose()


asyncio.run(run())
