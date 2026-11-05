import asyncio

from alembic import context
from sqlalchemy import Connection

from nexorq.domain.models import Base
from nexorq.infrastructure.database import create_database_engine
from nexorq.infrastructure.logging import configure_logging
from nexorq.infrastructure.runtime import new_event_loop
from nexorq.infrastructure.settings import Settings

settings = Settings()
configure_logging(settings)
target_metadata = Base.metadata


def migrate(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata)
    with context.begin_transaction():
        context.run_migrations()


async def run_online() -> None:
    engine = create_database_engine(settings)
    try:
        async with engine.connect() as connection:
            await connection.run_sync(migrate)
    finally:
        await engine.dispose()


if context.is_offline_mode():
    context.configure(
        url=settings.get_database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()
else:
    asyncio.run(run_online(), loop_factory=new_event_loop)
